"""FastAPI 编辑器服务（布局配置工具 + 项目/卡牌 REST API）。

空闲自动终止（防占用）：连续 idle_timeout 秒（默认 2h）无任何操作则进程退出。
「操作」= HTTP 请求，但前端自动轮询（/api/update/check，每 1min）不算——
否则挂着页面就永远不空闲。GUI 侧对所有请求失败弹「连接已断开」提示。
"""

import copy
import json
import os
import shutil
import threading
import time
from io import BytesIO
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image

import logging

from bwpdiy import __version__
from bwpdiy import updater
from bwpdiy.changelog import CHANGELOG
from bwpdiy.render.assets import get_library
from bwpdiy.render.portrait import render_field_portrait, render_portrait
from bwpdiy.render.entity import (
    entity_eligible, render_entity, validate_entity_layout, validate_entity_state)
from bwpdiy.render.layout import (
    FRAME_LAYOUT_TYPES, FRAME_LAYOUT_VARIANTS,
    get_type_layout, load_layouts, merge_card_layout, normalize_layouts, sparse_layouts)
from bwpdiy.render.mech import MECH_FRAMES, render_mechanism
from bwpdiy.render.pipeline import ARTWORK_MAX_PIXELS, TYPE_FRAME_CODE, render_card
from bwpdiy.resources import default_library_dir, layout_config_path
from bwpdiy.store import (
    SchemaError,
    StoreError,
    cleanup_unused_images,
    create_project,
    delete_card,
    delete_mechanism,
    delete_project,
    ensure_card_id,
    list_cards,
    list_mechanisms,
    list_projects,
    load_card,
    load_mechanism,
    load_project,
    new_card_version,
    new_mechanism_version,
    rename_project,
    save_card,
    save_mechanism,
    save_project_id,
)
from bwpdiy.store.projects import _expand_shorthand_id, artwork_file_in_use, atomic_write_bytes
from bwpdiy.store.schema import layout_numbers_valid
from bwpdiy.store.backup import (
    export_card_work, export_library_backup, export_mechanism_work, import_library_backup)
from bwpdiy.web.sample_cards import SAMPLE_CARDS

_STATIC = Path(__file__).parent / "static"
_SAMPLE_ART = Path(__file__).parent / "sample_art.png"  # 缺图占位（与样卡机制一致）
MAX_BACKUP_BYTES = 200 * 1024 * 1024

# 空闲统计排除的被动轮询路径（前端自动请求：更新检查每 1min、下载中进度每 1s，不算用户操作）
_IDLE_EXCLUDE_PATHS = {"/api/update/check", "/api/update/progress"}


def _png_response(img: Image.Image, headers: dict | None = None) -> Response:
    buf = BytesIO()
    img.save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png", headers=headers)


def _relevant_mechanism_terms(library_dir: Path, project: str, card: dict) -> tuple[str, ...]:
    owners = {card.get(key) for key in ("shikigami", "shikigami1", "shikigami2")}
    if card.get("type") == "式神":
        owners.add(card.get("name"))
    terms = []
    for mechanism in list_mechanisms(library_dir):
        if mechanism.get("global") is False:
            if mechanism.get("project") != project:
                continue
            owner = mechanism.get("shikigami")
            if owner and owner not in owners:
                continue
        name = mechanism.get("name")
        if isinstance(name, str) and len(name) > 1:
            terms.append(name)
    return tuple(dict.fromkeys(terms))


def _validate_layout_payload(request) -> None:
    if not isinstance(request, dict) or not request:
        raise HTTPException(422, "布局为空：拒绝覆盖现有配置")
    if not layout_numbers_valid(request):
        raise HTTPException(422, "布局数值必须是有限且绝对值不超过 8192 的数字")
    for card_type, type_layout in request.items():
        if card_type in ("对局式神", "幻境小图", "机制"):
            if not isinstance(type_layout, dict):
                raise HTTPException(422, f"布局形状非法: 「{card_type}」段必须是对象")
            if card_type == "对局式神":
                if not isinstance(type_layout.get("elements"), dict):
                    raise HTTPException(422, "布局形状非法: 「对局式神」段必须含 elements 对象")
                if type(type_layout.get("version")) is not int or type_layout["version"] != 2:
                    raise HTTPException(422, "布局数值非法: 「对局式神」version 必须为 2")
                try:
                    validate_entity_layout(type_layout)
                except ValueError as e:
                    raise HTTPException(422, f"布局数值非法: {e}") from e
            elif card_type == "幻境小图":
                elements = type_layout.get("elements")
                if (not isinstance(elements, dict)
                        or any(not isinstance(elements.get(name), dict)
                               for name in ("duo_frame", "durability"))):
                    raise HTTPException(422, "布局形状非法: 「幻境小图」段必须含 duo_frame/durability 对象")
            continue
        if (not isinstance(type_layout, dict)
                or "elements" not in type_layout or "text_regions" not in type_layout):
            raise HTTPException(422, f"布局形状非法: 类型 {card_type} 必须是含 elements/text_regions 键的对象")
        variants = type_layout.get("frame_variants", {})
        if not isinstance(variants, dict):
            raise HTTPException(422, f"布局形状非法: {card_type}.frame_variants 必须是对象")
        for variant, variant_layout in variants.items():
            if card_type not in FRAME_LAYOUT_TYPES or variant not in FRAME_LAYOUT_VARIANTS:
                raise HTTPException(422, f"布局框品非法: {card_type}/{variant}")
            if not isinstance(variant_layout, dict):
                raise HTTPException(422, f"布局形状非法: {card_type}/{variant} 必须是对象")
            for section in ("elements", "text_regions"):
                if section in variant_layout and not isinstance(variant_layout[section], dict):
                    raise HTTPException(422, f"布局形状非法: {card_type}/{variant}.{section} 必须是对象")


def _write_layout(path: Path, request: dict) -> None:
    data = json.dumps(request, ensure_ascii=False, indent=2)
    try:
        if path.is_file():
            shutil.copy2(path, path.with_name(path.name + ".bak"))
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(data, encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        raise HTTPException(422, f"布局写盘失败: {e}") from e


def create_app(assets_dir: Path, static_dir: Path | None = None,
               library_dir: Path | None = None,
               loopback_guard: bool = True,
               idle_timeout: float = 7200.0,
               on_idle=None, on_shutdown=None) -> FastAPI:
    assets_dir = Path(assets_dir)
    static_dir = Path(static_dir) if static_dir else _STATIC
    library_dir = Path(library_dir) if library_dir else default_library_dir()
    app = FastAPI(title="BWPDIY")
    app.state.assets_dir = assets_dir
    app.state.library_dir = library_dir
    app.state.last_activity = time.time()
    write_lock = threading.RLock()  # 多标签页/并发请求不得交叉写同一批 YAML 与图片

    @app.middleware("http")
    async def _activity_track(request, call_next):
        path = request.url.path
        if path not in _IDLE_EXCLUDE_PATHS:
            app.state.last_activity = time.time()
        is_write = (request.method in {"POST", "PUT", "PATCH", "DELETE"}
                    and path != "/api/client-log" and not path.endswith("preview"))
        if is_write and request.headers.get("sec-fetch-site", "").lower() == "cross-site":
            return JSONResponse(status_code=403, content={"detail": "拒绝跨站写操作"})
        if is_write and path != "/api/update/apply":
            with write_lock:
                response = await call_next(request)
        else:
            response = await call_next(request)
        if is_write:
            logging.getLogger("bwpdiy.web").debug(
                "本地写操作 %s %s -> HTTP %d", request.method, path, response.status_code)
        return response

    if idle_timeout > 0:
        def _watchdog():
            interval = min(60.0, max(0.05, idle_timeout / 4))
            while True:
                time.sleep(interval)
                if time.time() - app.state.last_activity >= idle_timeout:
                    if on_idle is not None:  # 测试注入
                        on_idle()
                    else:
                        print(f"已连续 {idle_timeout / 3600:g} 小时无操作，"
                              "服务自动终止（防占用），重新启动即可继续使用。", flush=True)
                        os._exit(0)
                    return

        threading.Thread(target=_watchdog, daemon=True,
                         name="bwpdiy-idle-watchdog").start()

    # Host 校验（防 DNS rebinding）：本机工具只应接受回环 Host——攻击者域名
    # 重绑定到 127.0.0.1 时浏览器带的是攻击者域名 Host，直接 400 堵住整条链。
    # testserver = FastAPI TestClient 默认 Host（浏览器不可能伪造该 Host 访问本机）。
    # 用户显式 --host 0.0.0.0 时由 __main__ 关掉本校验（并打告警）。
    _ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1", "testserver"}
    if loopback_guard:
        @app.middleware("http")
        async def _host_guard(request, call_next):
            raw = request.headers.get("host", "")
            # IPv6 形如 [::1]:8630，先拆方括号再按冒号取主机名
            host = raw[1:].split("]")[0] if raw.startswith("[") else raw.split(":")[0]
            if host not in _ALLOWED_HOSTS:
                return JSONResponse(status_code=400,
                                    content={"detail": "非法 Host 头"})
            return await call_next(request)

    # store 异常 → HTTP 状态码：按 StoreError.code 分派（not_found 404、already_exists 409，
    # 其余 invalid_name/invalid_data/forbidden/path_escape 均 422），不受消息内嵌资源名影响
    _STATUS_BY_CODE = {"not_found": 404, "already_exists": 409}

    @app.exception_handler(StoreError)
    def _store_error(request, exc: StoreError):
        return JSONResponse(status_code=_STATUS_BY_CODE.get(exc.code, 422),
                            content={"detail": str(exc)})

    @app.exception_handler(SchemaError)
    def _schema_error(request, exc: SchemaError):
        return JSONResponse(status_code=422, content={"detail": exc.errors})

    @app.get("/")
    def editor_page():
        return FileResponse(static_dir / "editor.html")

    @app.get("/api/layout")
    def get_layout():
        return JSONResponse(load_layouts(assets_dir))

    @app.put("/api/layout")
    async def put_layout(request: dict):
        _validate_layout_payload(request)
        _write_layout(layout_config_path(assets_dir), sparse_layouts(request))
        return {"ok": True}

    boot_id = int(time.time())  # 本次服务启动标识：前端据此只在启动后自动开一次「最近更新」

    @app.get("/api/version")
    def get_version():
        return {"version": __version__, "boot_id": boot_id,
                "notes": CHANGELOG.get(__version__, [])}

    @app.post("/api/client-log")
    def client_log(request: dict = Body(...)):
        """GUI 调试事件（仅 DEBUG 级）；限制长度并去除控制字符，避免日志注入。"""
        event = request.get("event")
        detail = request.get("detail", "")
        if (not isinstance(event, str) or not 1 <= len(event) <= 80
                or any(not (c.isalnum() or c in "_.-") for c in event)):
            raise HTTPException(422, "日志 event 须为 1–80 位字母、数字、点、下划线或连字符")
        if not isinstance(detail, str) or len(detail) > 500:
            raise HTTPException(422, "日志 detail 须为不超过 500 字符的字符串")
        detail = "".join(c if c >= " " else " " for c in detail)
        logging.getLogger("bwpdiy.gui").debug(
            "%s%s", event, f" | {detail}" if detail else "")
        return {"ok": True}

    @app.post("/api/shutdown")
    def manual_shutdown():
        if on_shutdown is None:
            raise HTTPException(503, "当前运行模式未配置手动退出")
        logging.getLogger("bwpdiy.web").info("手动按钮关闭")
        on_shutdown()
        return {"ok": True, "message": "服务即将关闭"}

    # ---------- 自动更新（仅 frozen exe 可一键替换；检查对全模式开放） ----------

    @app.get("/api/update/check")
    def update_check():
        return JSONResponse(updater.check_update())

    @app.get("/api/update/progress")
    def update_progress():
        return JSONResponse(updater.download_progress())

    @app.post("/api/update/apply")
    def update_apply():
        # 重新拉取 release 信息（不信前端传来的 URL），有更新才下载
        info = updater.check_update()
        if not info.get("has_update"):
            raise HTTPException(422, info.get("error") or "当前已是最新版本")
        try:
            latest = updater.download_and_schedule_restart(info)
        except Exception as e:
            raise HTTPException(422, f"更新失败: {e}") from e
        # 更新即将 os._exit（绕过 atexit）：退出前显式清理未使用卡图，失败不阻断更新
        try:
            deleted = cleanup_unused_images(library_dir)
            if deleted:
                logging.getLogger("bwpdiy.web").info("退出清理未使用卡图 %d 张：%s", len(deleted), deleted)
        except Exception:
            logging.getLogger("bwpdiy.web").exception("退出清理未使用卡图失败")
        return {"ok": True, "latest": latest, "message": "下载完成，程序将退出并自动更新重启"}

    @app.get("/api/samples")
    def get_samples():
        """六类型预览样卡字段（剥内部键/卡图），供 GUI 卡牌内容输入框预填。"""
        return JSONResponse({
            t: {k: v for k, v in card.items()
                if not k.startswith("_") and k != "artwork"}
            for t, card in SAMPLE_CARDS.items()
        })

    @app.post("/api/preview")
    async def preview(request: dict):
        card_type = request.get("type")
        if card_type not in TYPE_FRAME_CODE:
            raise HTTPException(400, f"未知卡牌类型: {card_type}")
        card = copy.deepcopy(SAMPLE_CARDS[card_type])
        override = request.get("card")
        if override is not None:
            if not isinstance(override, dict):
                raise HTTPException(400, "card 必须是对象")
            for k, v in override.items():
                if k.startswith("_"):
                    continue  # 内部键（如 _base_dir/_duo）不接受外部注入（纵深防御）
                # 嵌套 artwork 按键合并而非整体替换（避免丢 images 列表）
                if k == "artwork" and isinstance(v, dict):
                    card["artwork"].update(v)
                else:
                    card[k] = v
        try:
            # 协战样卡勾双式神框时注入占位派系（无项目上下文）：空菱形+派系标，
            # 供布局页定位派系标（与官方示例的空槽位观感一致）
            if (card.get("type") == "协战" and card.get("duo_frame")
                    and "_duo" not in card):
                card["_duo"] = [{"faction": "苍叶"}, {"faction": "青岚"}]
            info: dict = {}
            img = render_card(card, assets_dir, layout=request["layout"], info=info)
        except Exception as e:
            raise HTTPException(422, f"渲染失败: {e}") from e
        # 紧致裁剪图 + 裁剪原点响应头（卡面空间，与布局坐标同系）：布局页覆盖层/鼠标据此换算
        ox, oy = info["crop_origin"]
        return _png_response(img, headers={"X-Crop-Offset": f"{ox},{oy}"})

    @app.post("/api/entity-preview")
    async def entity_preview(request: dict = Body(...)):
        project = request.get("project")
        if project is not None:
            if not isinstance(project, str) or not project:
                raise HTTPException(422, "project 必须是非空字符串")
            list_cards(library_dir, project)
        card = request.get("card")
        state = request.get("state")
        entity_layout = request.get("layout")
        try:
            if not isinstance(card, dict):
                raise ValueError("card 必须是对象")
            if not entity_eligible(card):
                raise ValueError("该卡牌类型不支持对局式神渲染")
            validate_entity_state(state)
            if project is not None:
                card = _with_artwork_fallback(card, library_dir / project / "images")
            else:
                card = {k: copy.deepcopy(v) for k, v in card.items()
                        if not k.startswith("_") and k != "artwork"}
                card["_base_dir"] = str(_SAMPLE_ART.parent)
                card["artwork"] = {"images": [{"path": _SAMPLE_ART.name}]}
            if entity_layout is None:
                entity_layout = get_type_layout(load_layouts(assets_dir), "对局式神")
            elif not isinstance(entity_layout, dict):
                raise ValueError("layout 必须是对象")
            info: dict = {}
            img = render_entity(card, state, assets_dir, layout=entity_layout, info=info,
                                width=request.get("width"), height=request.get("height"))
        except Exception as e:
            raise HTTPException(422, f"渲染失败: {e}") from e
        ox, oy = info["crop_origin"]
        return _png_response(img, headers={"X-Crop-Offset": f"{ox},{oy}"})

    @app.post("/api/field-portrait-preview")
    async def field_portrait_layout_preview(request: dict = Body(...)):
        """幻境小图全局布局预览：使用内置样图，不读取或写入用户作品。"""
        field_layout = request.get("layout")
        if field_layout is None:
            field_layout = load_layouts(Path(assets_dir))["幻境小图"]
        try:
            if not isinstance(field_layout, dict) or not layout_numbers_valid(field_layout):
                raise ValueError("layout 必须是数值有限且限幅的对象")
            elements = field_layout.get("elements")
            if (not isinstance(elements, dict)
                    or any(not isinstance(elements.get(name), dict)
                           for name in ("duo_frame", "durability"))):
                raise ValueError("幻境小图布局必须含 duo_frame/durability 对象")
            info: dict = {}
            img = render_field_portrait(
                get_library(Path(assets_dir)), elements["duo_frame"],
                {"path": str(_SAMPLE_ART)}, request.get("durability", 5),
                elements["durability"], info=info,
                width=request.get("width"), height=request.get("height"),
                with_icon=request.get("icon", True), with_number=request.get("number", True),
                glow=request.get("glow", True))
        except Exception as e:
            raise HTTPException(422, f"渲染失败: {e}") from e
        ox, oy = info["crop_origin"]
        return _png_response(img, headers={"X-Crop-Offset": f"{ox},{oy}"})

    # ---------- 作品/卡库备份 ----------

    @app.post("/api/backup/work")
    def backup_work(request: dict):
        kind = request.get("kind")
        data = request.get("data")
        if not isinstance(data, dict):
            raise HTTPException(422, "作品数据必须是对象")
        if kind == "card":
            project = request.get("project")
            load_card(library_dir, project, request.get("stem"))
            work, missing = export_card_work(library_dir, project, data)
        elif kind == "mechanism":
            data = copy.deepcopy(data)
            load_mechanism(library_dir, request.get("stem"))
            project = request.get("project") or data.get("project") or "默认项目"
            work = export_mechanism_work(project, data)
            missing = 0
        else:
            raise HTTPException(422, "作品类型必须是 card 或 mechanism")
        return JSONResponse(work, headers={
            "Content-Disposition": 'attachment; filename="bwpdiy-work.json"',
            "X-BWPDIY-Missing-Images": str(missing),
        })

    @app.get("/api/backup/library")
    def backup_library():
        with write_lock:
            backup, missing = export_library_backup(library_dir, load_layouts(Path(assets_dir)))
        return JSONResponse(backup, headers={
            "Content-Disposition": 'attachment; filename="bwpdiy-library.json"',
            "X-BWPDIY-Missing-Images": str(missing),
        })

    @app.post("/api/backup/import")
    async def backup_import(request: Request, apply_layout: int = 0):
        if apply_layout not in (0, 1):
            raise HTTPException(422, "apply_layout 只允许 0 或 1")
        raw = await request.body()
        if len(raw) > MAX_BACKUP_BYTES:
            raise HTTPException(413, "备份文件超过 200 MiB")
        try:
            source = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError, RecursionError) as e:
            raise HTTPException(422, f"备份 JSON 解析失败: {e}") from e
        if apply_layout and isinstance(source, dict) and isinstance(source.get("layouts"), dict):
            layouts = source["layouts"].get("layouts")
            if isinstance(layouts, dict):
                _validate_layout_payload(normalize_layouts(layouts))
        result = import_library_backup(
            library_dir, source, layout_path=layout_config_path(Path(assets_dir)),
            apply_layout=bool(apply_layout))
        logging.getLogger("bwpdiy.web").info(
            "卡库导入完成：项目 %d、卡牌版本 %d、机制版本 %d",
            result["projects"], result["cards"], result["mechanisms"])
        return result

    # ---------- 项目/卡牌 REST ----------

    @app.get("/api/projects")
    def get_projects():
        return JSONResponse(list_projects(library_dir))

    @app.get("/api/projects/meta")
    def get_projects_meta():
        return JSONResponse({name: load_project(library_dir, name)["id"]
                             for name in list_projects(library_dir)})

    @app.post("/api/projects")
    async def post_project(request: dict):
        create_project(library_dir, request.get("name"), request.get("id", ""),
                       request.get("release_date", ""))
        return {"ok": True}

    @app.get("/api/projects/{name}/meta")
    def get_project_meta(name: str):
        return load_project(library_dir, name)

    @app.put("/api/projects/{name}/meta")
    async def put_project_meta(name: str, request: dict):
        if "release_date" in request:
            save_project_id(library_dir, name, request.get("id"), request["release_date"])
        else:
            save_project_id(library_dir, name, request.get("id"))
        saved = load_project(library_dir, name)
        return {"ok": True, **saved}

    @app.put("/api/projects/{name}")
    async def put_project(name: str, request: dict):
        rename_project(library_dir, name, request.get("new_name"))
        return {"ok": True}

    @app.delete("/api/projects/{name}")
    def remove_project(name: str):
        delete_project(library_dir, name)
        return {"ok": True}

    @app.get("/api/projects/{project}/cards")
    def get_cards(project: str):
        return JSONResponse(list_cards(library_dir, project))

    @app.get("/api/projects/{project}/cards/{card}")
    def get_card(project: str, card: str):
        return JSONResponse(load_card(library_dir, project, card))

    @app.put("/api/projects/{project}/cards/{card}")
    async def put_card(project: str, card: str, request: dict):
        # save_card 返回 (path, updated)：式神卡改名时自动联动同项目卡的所属式神引用，
        # updated 为被更新卡的卡名列表（前端据此提示并刷新列表）；
        # stem 为最终文件名——无 id 卡改名时服务端已把 yaml 重命名为新卡名，前端据此切换选中
        path, updated = save_card(library_dir, project, card, request)
        saved = load_card(library_dir, project, path.stem)
        return {"ok": True, "updated": updated, "stem": path.stem, "id": saved["id"]}

    @app.post("/api/projects/{project}/cards/{card}/new_version")
    def post_card_new_version(project: str, card: str, request: dict = Body(...)):
        """复制最新版本创建新日期版本（body {date}，留空取当天）；返回新文件 stem。"""
        path = new_card_version(library_dir, project, card, request.get("date", ""))
        return {"ok": True, "stem": path.stem}

    @app.delete("/api/projects/{project}/cards/{card}")
    def remove_card(project: str, card: str):
        delete_card(library_dir, project, card)
        return {"ok": True}

    @app.post("/api/projects/{project}/cards/{card}/preview")
    async def preview_project_card(project: str, card: str, request: dict = Body(None)):
        card_data = load_card(library_dir, project, card)  # 卡牌不存在 → StoreError → 404
        override = (request or {}).get("card")
        if override is not None:
            # 编辑期实时预览：整体替换为表单数据（含未保存修改与 artwork offset/scale），
            # 卡图路径仍受 _with_artwork_fallback 的 images/ 基准目录约束
            if not isinstance(override, dict):
                raise HTTPException(400, "card 必须是对象")
            card_data = copy.deepcopy(override)
        if card_data.get("type") == "协战" and card_data.get("duo_frame"):
            card_data["_duo"] = [_duo_slot(library_dir, project, card_data.get(f))
                                 for f in ("shikigami1", "shikigami2")]
        try:
            card_data = _with_artwork_fallback(card_data, library_dir / project / "images")
            req_layout = (request or {}).get("layout")
            if req_layout is None and isinstance(card_data.get("layout"), dict):
                # 单卡布局覆盖：叠加到该卡实际框品的全局布局（导出同路）
                base = get_type_layout(load_layouts(Path(assets_dir)), card_data["type"],
                                       card_data.get("frame_variant", "norm"))
                req_layout = merge_card_layout(base, card_data["layout"])
            info: dict = {}
            # crop=True 紧致原尺寸（预览=导出形状）+ 裁剪原点（布局页覆盖层换算）
            img = render_card(
                card_data, assets_dir, layout=req_layout, info=info,
                semantic_terms=_relevant_mechanism_terms(library_dir, project, card_data))
        except Exception as e:
            raise HTTPException(422, f"渲染失败: {e}") from e
        ox, oy = info["crop_origin"]
        return _png_response(img, headers={"X-Crop-Offset": f"{ox},{oy}"})

    @app.post("/api/projects/{project}/cards/{card}/portrait_preview")
    async def portrait_preview(project: str, card: str, request: dict = Body(None)):
        """主要式神头像或幻境小图预览：双式神框单槽位，按布局 2 倍渲染。

        变换取表单/落盘的 portrait 段（式神缺省 0/0/1/0，幻境缺省 0/0/2/0）；式神派系标随 faction，
        幻境右下角追加固定白色耐久大图标与数值。缺卡图只画空槽位。
        衍生物式神不使用头像预览/导出。
        """
        card_data = load_card(library_dir, project, card)
        override = (request or {}).get("card")
        if override is not None:
            if not isinstance(override, dict):
                raise HTTPException(400, "card 必须是对象")
            card_data = copy.deepcopy(override)
        ctype = card_data.get("type")
        if ctype not in ("式神", "幻境"):
            raise HTTPException(400, "小图预览仅适用于式神或幻境牌")
        if ctype == "式神" and card_data.get("shikigami"):
            raise HTTPException(400, "衍生物式神不使用头像预览")
        layouts = load_layouts(Path(assets_dir))
        if ctype == "幻境":
            field_elements = layouts.get("幻境小图", {}).get("elements", {})
            elem = field_elements.get("duo_frame")
            durability_elem = field_elements.get("durability")
            if elem is None or durability_elem is None:
                raise HTTPException(422, "渲染失败: 布局缺失幻境小图元素")
        else:
            elem = layouts.get("协战", {}).get("elements", {}).get("duo_frame")
            durability_elem = None
            if elem is None:
                raise HTTPException(422, "渲染失败: 布局缺失协战 duo_frame 元素")
        # 卡图路径解析与越界防护口径同 _duo_slot；缺图 → None（空槽位）
        portrait = card_data.get("portrait")
        portrait = portrait if isinstance(portrait, dict) else {}
        art_ref = _resolve_art_ref(card_data, library_dir / project / "images",
                                   transform=portrait,
                                   default_scale=2.0 if ctype == "幻境" else 1.0)
        try:
            lib = get_library(Path(assets_dir))
            with_frame = portrait.get("frame", True) is not False
            if ctype == "幻境":
                img = render_field_portrait(
                    lib, elem, art_ref, card_data["durability"], durability_elem,
                    with_frame=with_frame, with_icon=portrait.get("icon", True),
                    with_number=portrait.get("number", True),
                    glow=portrait.get("glow", True))
            else:
                img = render_portrait(lib, elem, art_ref, card_data.get("faction"),
                                      faction_style=card_data.get("faction_style"),
                                      with_frame=with_frame)
        except Exception as e:
            raise HTTPException(422, f"渲染失败: {e}") from e
        return _png_response(img)

    _ART_EXTS = {".png", ".jpg", ".jpeg", ".webp"}

    @app.post("/api/projects/{project}/cards/{card}/artwork")
    async def post_artwork(project: str, card: str, request: Request):
        """上传卡图：裸字节 body + filename 查询参数（只取扩展名）。

        编号查询参数覆盖当前表单的 id/token/所属字段；空白 ID 先自动补号，再按 <id><ext>
        落盘，对齐 BWPro 按 id 取卡图的约定；同 id 复用同名文件（覆盖写），不同版本不同 id 各自成文。
        若目标图已被其他卡组引用，改用 _2/_3 后缀，
        避免新卡上传覆盖旧卡图片；同组多版本仍共享并允许覆盖。
        修改 id 不重命名已有卡图（其他卡可能正引用该文件）；未引用图片由退出清理处理。
        图片真实性/像素上限在写盘前校验；写盘后走 save_card 更新 artwork.images[0].path
        （保留已有 offset/scale），schema 不过则删图回滚（仅当本次真正写了新文件）。
        """
        ext = Path(request.query_params.get("filename", "")).suffix.lower()
        if ext not in _ART_EXTS:
            raise HTTPException(422, f"不支持的图片格式「{ext or '无扩展名'}」，支持 png/jpg/jpeg/webp")
        data = await request.body()
        if not data:
            raise HTTPException(422, "上传内容为空")
        try:
            img = Image.open(BytesIO(data))
            if img.width * img.height > ARTWORK_MAX_PIXELS:
                raise HTTPException(422, f"图片过大: {img.width}×{img.height} 超像素上限")
            img.load()  # 全量解码，拒绝伪造/截断图片
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(422, f"不是有效的图片文件: {e}") from e
        card_data = load_card(library_dir, project, card)  # 卡牌不存在 → 404；卡名合法性在此校验
        if "id" in request.query_params:
            card_data["id"] = request.query_params["id"]  # 表单当前 id（可尚未保存）
        if "token" in request.query_params:
            token = request.query_params["token"]
            if token not in ("0", "1"):
                raise HTTPException(422, "token 查询参数只允许 0 或 1")
            if token == "1":
                card_data["token"] = True
            else:
                card_data.pop("token", None)
        for field in ("shikigami", "shikigami1", "shikigami2"):
            if field in request.query_params:
                card_data[field] = request.query_params[field]
        _expand_shorthand_id(library_dir / project, card_data)  # 两位简写与保存同口径展开
        ensure_card_id(library_dir, project, card_data)
        stem = card_data["id"]
        stem = "".join(c for c in str(stem) if c not in '<>:"/\\|?*').strip().rstrip(". ")
        _WIN_RESERVED = {"CON", "PRN", "AUX", "NUL",
                         *(f"COM{i}" for i in range(1, 10)),
                         *(f"LPT{i}" for i in range(1, 10))}
        if not stem or stem.upper() in _WIN_RESERVED:
            raise HTTPException(422, "卡名/id 无法用作文件名：请先填写卡名（或 id）")
        raw_artwork = card_data.get("artwork")
        artwork = dict(raw_artwork) if isinstance(raw_artwork, dict) else {}
        raw_images = artwork.get("images")
        old_images = raw_images if isinstance(raw_images, list) else []
        first = dict(old_images[0]) if old_images and isinstance(old_images[0], dict) else {}
        filename = f"{stem}{ext}"
        suffix = 2
        while artwork_file_in_use(library_dir, project, filename, exclude_card=card_data):
            filename = f"{stem}_{suffix}{ext}"
            suffix += 1
        if filename != f"{stem}{ext}":
            logging.getLogger("bwpdiy.web").info(
                "卡图文件名冲突规避：%s/%s 使用 %s（%s 已被其他卡引用）",
                project, card, filename, f"{stem}{ext}")
        first["path"] = filename
        artwork["images"] = [first, *old_images[1:]]
        card_data["artwork"] = artwork
        images_dir = library_dir / project / "images"
        images_dir.mkdir(parents=True, exist_ok=True)
        if images_dir.resolve().parent != (library_dir / project).resolve():
            raise HTTPException(422, "卡图目录越出项目目录，已拒绝写盘")
        target = images_dir / filename
        try:
            old_bytes = target.read_bytes() if target.is_file() else None
            if old_bytes != data:
                atomic_write_bytes(target, data)  # 同名同内容复用；异常不得截断旧图
        except OSError as e:
            raise HTTPException(422, f"卡图写盘失败: {e}") from e
        try:
            save_card(library_dir, project, card, card_data)
        except Exception:
            if old_bytes is None:
                target.unlink(missing_ok=True)  # schema 不过：删图回滚，不留孤儿文件
            elif old_bytes != data:
                atomic_write_bytes(target, old_bytes)  # 同名覆盖：还原原文件内容
            raise
        return {"ok": True, "path": filename, "id": card_data["id"]}

    # ---------- 机制 REST（统一存 library/mechanisms/，前端按项目/式神归属筛选） ----------

    def _saved_mech_layout() -> dict | None:
        """已保存布局的「机制」段（缺段时 load_layouts 已从包内默认补齐）。"""
        return load_layouts(Path(assets_dir)).get("机制")

    @app.get("/api/mechanisms")
    def get_mechanisms():
        return JSONResponse(list_mechanisms(library_dir))

    @app.post("/api/mechanisms/{name}/new_version")
    def post_mech_new_version(name: str, request: dict = Body(...)):
        """机制新版本：按 name 归组复制最新版（body {date}，留空取当天）。"""
        path = new_mechanism_version(library_dir, name, request.get("date", ""))
        return {"ok": True, "stem": path.stem}

    @app.post("/api/mechanisms")
    async def post_mechanism(request: dict):
        name = request.get("name") if isinstance(request, dict) else None
        if not isinstance(name, str) or not name.strip():
            raise HTTPException(422, "字段 name：必填且必须是非空字符串")
        try:
            load_mechanism(library_dir, name)
        except StoreError as e:
            if e.code != "not_found":
                raise
        else:
            raise StoreError(f"机制已存在：{name}", code="already_exists")
        path = save_mechanism(library_dir, name, request)
        return {"ok": True, "stem": path.stem}

    @app.get("/api/mechanisms/{name}")
    def get_mechanism(name: str):
        return JSONResponse(load_mechanism(library_dir, name))

    @app.put("/api/mechanisms/{name}")
    async def put_mechanism(name: str, request: dict):
        # save_mechanism：data["name"] 与路径名不一致时视为改名，联动重命名文件，
        # stem 为最终文件名，前端据此切换选中（与卡牌保存口径一致）
        path = save_mechanism(library_dir, name, request)
        return {"ok": True, "stem": path.stem}

    @app.delete("/api/mechanisms/{name}")
    def remove_mechanism(name: str):
        delete_mechanism(library_dir, name)
        return {"ok": True}

    @app.post("/api/mechanisms/{name}/preview")
    async def preview_mechanism(name: str, request: dict = Body(None)):
        """机制预览：body 可带未保存表单数据（mechanism 键整体替换）直接渲染，
        与卡牌 preview 同口径；返回 PNG。"""
        mech = load_mechanism(library_dir, name)  # 不存在 → StoreError → 404
        override = (request or {}).get("mechanism")
        if override is not None:
            if not isinstance(override, dict):
                raise HTTPException(400, "mechanism 必须是对象")
            mech = copy.deepcopy(override)
        try:
            img = render_mechanism(mech, assets_dir, layout=_saved_mech_layout(),
                                   chars_per_line=mech.get("chars_per_line", 12))
        except Exception as e:
            raise HTTPException(422, f"渲染失败: {e}") from e
        return _png_response(img)

    @app.post("/api/mech-preview")
    async def mech_layout_preview(request: dict):
        """布局设置「机制」页预览：body {frame, mechanism?, layout?}——frame 必填
        （三画布逐框各发一次）；mechanism 缺省用内置示例；layout 缺省用已保存
        「机制」段；badge 仅 seal 框保留（其余框剥离，免触发交叉校验）。"""
        frame = (request or {}).get("frame")
        if frame not in MECH_FRAMES:
            raise HTTPException(400, f"未知机制框类型: {frame}")
        mech = (request or {}).get("mechanism")
        if not isinstance(mech, dict) or not mech:
            mech = {"name": "示例机制",
                    "text": "获得[[迅捷]]与 #ll 1 点力量。\n第二行描述。"}
        mech = {**mech, "frame": frame}
        if frame != "seal":
            mech.pop("badge", None)
        layout = (request or {}).get("layout")
        if layout is None:
            layout = _saved_mech_layout()
        elif not isinstance(layout, dict):
            raise HTTPException(400, "layout 必须是对象")
        try:
            info: dict = {}
            img = render_mechanism(mech, assets_dir, layout=layout, info=info)
        except Exception as e:
            raise HTTPException(422, f"渲染失败: {e}") from e
        # 实际文本块矩形（裁剪后坐标系）随响应头返回，GUI 据此画浅绿区域轮廓
        rect = ",".join(str(round(info[k])) for k in
                        ("text_x", "text_top", "text_width", "text_height"))
        return _png_response(img, headers={"X-Text-Rect": rect})

    # 所有 API/页面路由之后挂载：根路径仍由 editor_page 处理，静态文件按文件名提供。
    app.mount("/", StaticFiles(directory=static_dir), name="static")
    return app


def _resolve_art_ref(card: dict, images_dir: Path,
                     transform: dict | None = None, default_scale: float = 1.0) -> dict | None:
    """首图路径解析：缺省 <id 或卡名>.png（id 留空回退卡名），相对路径基于项目 images/；
    resolve(strict)+relative_to 双重越界防护（符号链接被 strict resolve 解析后拦截）。
    缺图/越界 → None。transform 非空时按四键提取变换（缩放缺省 default_scale，bool 不算数）。"""
    images = card.get("artwork", {})
    images = images.get("images") if isinstance(images, dict) else None
    first = images[0] if isinstance(images, list) and images else None
    ref = dict(first) if isinstance(first, dict) else {}
    raw_path = ref.get("path")
    if not isinstance(raw_path, str) or not raw_path:
        raw_path = f"{card.get('id') or card.get('name', '')}.png"
    art_path = Path(raw_path)
    if not art_path.is_absolute():
        art_path = images_dir / art_path
    try:
        art_path = art_path.resolve(strict=True)
        art_path.relative_to(images_dir.resolve())
    except (OSError, ValueError):
        return None
    art = {"path": str(art_path)}
    if transform is not None:
        for k, default in (("offset_x", 0), ("offset_y", 0),
                           ("scale", default_scale), ("rotate", 0)):
            v = transform.get(k)
            art[k] = (v if isinstance(v, (int, float))
                      and not isinstance(v, bool) else default)
    return art


def _duo_slot(library_dir: Path, project: str, shikigami_name) -> dict | None:
    """双式神框单槽位数据：按名在项目 shikigami/ 找式神卡，取首图（缺省口径同
    pipeline._artwork_ref）与派系；缺式神（未引用/未找到）→ None（空槽位）。

    返回 {"faction": 派系, "art": {...}}：faction 可缺（渲染层无相/缺派系不画小标）；
    图缺失/越出 images/ 时 slot 保留 faction 但无 art（空菱形+派系标，便于布局定位）。
    """
    if not isinstance(shikigami_name, str) or not shikigami_name:
        return None
    pdir = library_dir / project
    entries = list_cards(library_dir, project).get("shikigami", [])
    stem = next((e["stem"] for e in entries if e["name"] == shikigami_name), None)
    if stem is None:
        return None
    shiki = load_card(library_dir, project, stem)
    slot = {}
    faction = shiki.get("faction")
    if isinstance(faction, str):
        slot["faction"] = faction
    style = shiki.get("faction_style")  # 派系标样式随式神设置（缺省渲染层回退 2）
    if isinstance(style, int) and not isinstance(style, bool):
        slot["faction_style"] = style
    images_dir = pdir / "images"
    # 头像变换取式神卡 portrait 段（缺省 0/0/1/0 自动居中填满），不复用卡图变换
    portrait = shiki.get("portrait")
    portrait = portrait if isinstance(portrait, dict) else {}
    art = _resolve_art_ref(shiki, images_dir, transform=portrait)
    if art is not None:
        slot["art"] = art
    return slot


def _with_artwork_fallback(card: dict, images_dir: Path) -> dict:
    """artwork 基准目录设为项目 images/；无 images 或首图文件缺失时回退占位图（与样卡一致）。

    store 刻意 load 不校验（支持手改 yaml），此处对 artwork 形状容错：
    artwork 非映射、images 非列表、首图非映射、path 非字符串一律视为无图，回退占位。
    """
    card = dict(card)
    card["_base_dir"] = str(images_dir)
    raw_artwork = card.get("artwork")
    artwork = dict(raw_artwork) if isinstance(raw_artwork, dict) else {}
    images = artwork.get("images")
    first = images[0] if isinstance(images, list) and images else None
    ref = dict(first) if isinstance(first, dict) else {}
    raw_path = ref.get("path")
    if not isinstance(raw_path, str) or not raw_path:
        raw_path = f"{card.get('id') or card.get('name', '')}.png"  # 缺省 <id>.png，id 留空回退卡名
    art_path = Path(raw_path)
    if not art_path.is_absolute():
        art_path = images_dir / art_path
    try:
        art_path.resolve().relative_to(images_dir.resolve())
    except ValueError:
        raise ValueError(f"卡图路径越出基准目录: {raw_path}") from None
    if not art_path.is_file():
        ref = {k: ref[k] for k in ("offset_x", "offset_y", "scale", "rotate")
               if k in ref and isinstance(ref[k], (int, float))}
        # 占位图在包内、不在项目 images/ 下：基准目录随之切到占位图所在目录，
        # 以通过渲染层的「卡图必须位于基准目录内」校验
        card["_base_dir"] = str(_SAMPLE_ART.parent)
        ref["path"] = _SAMPLE_ART.name
        artwork["images"] = [ref]
    card["artwork"] = artwork
    return card
