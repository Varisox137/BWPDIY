"""web 层（FastAPI 编辑器后端）测试：布局读写 API 与样卡预览。"""

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bwpdiy.web.app import create_app

ASSETS = Path(__file__).resolve().parent.parent / "assets"


@pytest.fixture()
def assets_dir(web_assets_dir) -> Path:
    return web_assets_dir


@pytest.fixture()
def client(assets_dir, web_layout_json):
    client = TestClient(create_app(assets_dir))
    config = Path.home() / ".bwpdiy" / "layout.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(web_layout_json, encoding="utf-8")
    return client


def test_get_layout(client):
    r = client.get("/api/layout")
    assert r.status_code == 200
    assert "战斗" in r.json()


def test_editor_static_assets(client):
    """拆分后的 HTML 引用必须由真实服务提供，且不得遮蔽现有 API。"""
    for name in ("editor.css", "editor-tutorial.css", "editor-core.js", "editor-cards.js",
                 "editor-battle.js", "editor-mech.js", "editor-layout.js", "editor-tutorial.js",
                 "editor-backup.js", "editor-main.js"):
        r = client.get(f"/{name}")
        assert r.status_code == 200 and r.content
    assert client.get("/api/version").status_code == 200


def test_number_inputs_leave_room_for_spinner_and_digits():
    css = (Path(__file__).resolve().parent.parent /
           "bwpdiy/web/static/editor.css").read_text(encoding="utf-8")
    assert '#c-form input[type="number"] { width: 92px; }' in css
    assert '#b-form input[type="number"] { width: 92px; }' in css
    assert '#l-props input[type="number"] { width: 72px; }' in css
    assert '#l-cardprops input[type="number"] { width: 72px; }' in css


def test_new_work_default_faction_style_controls_and_flexible_sidebar():
    static = Path(__file__).resolve().parent.parent / "bwpdiy/web/static"
    cards = (static / "editor-cards.js").read_text(encoding="utf-8")
    mech = (static / "editor-mech.js").read_text(encoding="utf-8")
    css = (static / "editor.css").read_text(encoding="utf-8")
    assert "defaultStyleSelect('faction')" in cards
    assert "defaultStyleSelect('inline')" in cards and "defaultStyleSelect('inline')" in mech
    assert "if (inlineStyle !== 1) payload.inline_faction_style = inlineStyle;" in mech
    assert "#c-form .art-row" in css and "min-width: 48px" in css

def test_idle_activity_tracks_requests(client, monkeypatch):
    """空闲统计：普通请求刷新活动时间；/api/update/check（前端 1min 自动轮询）不刷新。"""
    from bwpdiy import updater
    monkeypatch.setattr(updater, "check_update",
                        lambda: {"current": "x", "frozen": False, "has_update": False})
    app = client.app
    client.get("/")
    t1 = app.state.last_activity
    client.get("/api/update/check")
    assert app.state.last_activity == t1
    client.get("/api/layout")
    assert app.state.last_activity >= t1


def test_idle_watchdog_fires(tmp_path):
    """看门狗：超过 idle_timeout 无操作触发 on_idle（默认实现为打印并退出进程）。"""
    import threading
    fired = threading.Event()
    create_app(ASSETS, library_dir=tmp_path / "library", idle_timeout=0.1,
               on_idle=fired.set)
    assert fired.wait(3)


def test_manual_shutdown(assets_dir, tmp_path, caplog):
    """手动退出按钮：响应成功、调用退出回调，并以 INFO 记录明确原因。"""
    import logging
    called = []
    client = TestClient(create_app(
        assets_dir, library_dir=tmp_path / "library", on_shutdown=lambda: called.append(True)))
    with caplog.at_level(logging.INFO):
        r = client.post("/api/shutdown")
    assert r.status_code == 200 and r.json()["ok"]
    assert called == [True]
    assert any(rec.name == "bwpdiy.web" and rec.getMessage() == "手动按钮关闭"
               for rec in caplog.records)


def test_host_guard(client):
    """Host 校验（防 DNS rebinding）：非回环 Host 一律 400；回环/testserver 放行。"""
    assert client.get("/api/layout", headers={"host": "evil.example.com"}).status_code == 400
    assert client.get("/api/layout", headers={"host": "attacker.com:8630"}).status_code == 400
    for ok in ("127.0.0.1:8630", "localhost:8630", "[::1]:8630", "testserver"):
        assert client.get("/api/version", headers={"host": ok}).status_code == 200


def test_cross_site_write_is_rejected(client):
    """Host 正确也不能替代 CSRF 防护：浏览器跨站写操作一律 403。"""
    r = client.post("/api/update/apply", headers={"sec-fetch-site": "cross-site"})
    assert r.status_code == 403 and "跨站" in r.json()["detail"]


def test_layout_rejects_nonfinite_numbers(client):
    import json
    layouts = client.get("/api/layout").json()
    layouts["战斗"]["elements"]["name"]["pos"][0] = float("nan")
    r = client.put("/api/layout", content=json.dumps(layouts),
                   headers={"Content-Type": "application/json"})
    assert r.status_code == 422


def test_version_carries_changelog(client):
    """/api/version 附带当前版本更新说明（「最近更新」弹窗数据源）与本次启动 boot_id。"""
    from bwpdiy import __version__
    from bwpdiy.changelog import CHANGELOG
    data = client.get("/api/version").json()
    assert data["version"] == __version__
    assert isinstance(data["boot_id"], int)
    assert data["notes"] == CHANGELOG.get(__version__, [])
    assert CHANGELOG.get(__version__), "当前版本必须在 changelog.py 登记更新说明"


def test_client_debug_log_and_write_operation_log(client, caplog):
    """GUI 事件与本地写操作均落 DEBUG；控制字符不得伪造额外日志行。"""
    import logging
    with caplog.at_level(logging.DEBUG):
        r = client.post("/api/client-log", json={
            "event": "button.click", "detail": "保存\n伪造级别"})
        assert r.status_code == 200 and r.json()["ok"]
        client.put("/api/layout", json=client.get("/api/layout").json())
    gui = next(rec for rec in caplog.records if rec.name == "bwpdiy.gui")
    assert gui.levelno == logging.DEBUG
    assert gui.getMessage() == "button.click | 保存 伪造级别"
    assert any(rec.name == "bwpdiy.web" and "本地写操作 PUT /api/layout -> HTTP 200"
               in rec.getMessage() for rec in caplog.records)


@pytest.mark.parametrize("body", [
    {}, {"event": "bad event"}, {"event": "x" * 81},
    {"event": "button.click", "detail": 1},
    {"event": "button.click", "detail": "x" * 501},
])
def test_client_debug_log_rejects_invalid_payload(client, body):
    assert client.post("/api/client-log", json=body).status_code == 422


def test_preview_rejects_artwork_path_escape(client):
    """预览接口的卡图路径不得越出基准目录（绝对路径/.. 一律 422）。"""
    body = {"type": "式神", "layout": client.get("/api/layout").json()["式神"]}
    for bad in ("/etc/passwd.png", "C:/Windows/x.png", "../escape.png"):
        b = dict(body, card={"artwork": {"images": [{"path": bad}]}})
        r = client.post("/api/preview", json=b)
        assert r.status_code == 422 and "越出基准目录" in r.json()["detail"]


def test_put_layout_roundtrip(client, assets_dir, tmp_path):
    r = client.get("/api/layout")
    layouts = r.json()
    layouts["战斗"]["elements"]["rarity"]["pos"] = [200, 200]
    r = client.put("/api/layout", json=layouts)
    assert r.status_code == 200 and r.json()["ok"]
    assert client.get("/api/layout").json()["战斗"]["elements"]["rarity"]["pos"] == [200, 200]
    # 写盘字节格式：UTF-8 未转义中文 + indent=2 风格
    raw = (Path.home() / ".bwpdiy" / "layout.json").read_text(encoding="utf-8")
    assert '"战斗"' in raw and "\\u" not in raw
    assert '\n  "战斗"' in raw


def test_frozen_put_layout_writes_home_not_packaged_assets(assets_dir, tmp_path, monkeypatch):
    from bwpdiy import resources

    home = tmp_path / "home"
    monkeypatch.setattr(resources, "is_frozen", lambda: True)
    monkeypatch.setattr(resources.Path, "home", lambda: home)
    client = TestClient(create_app(assets_dir, library_dir=tmp_path / "library"))
    layouts = client.get("/api/layout").json()
    layouts["战斗"]["elements"]["name"]["pos"] = [9, 10]

    assert client.put("/api/layout", json=layouts).status_code == 200
    config = home / ".bwpdiy" / "layout.json"
    assert config.is_file()
    assert client.get("/api/layout").json()["战斗"]["elements"]["name"]["pos"] == [9, 10]
    assert not (assets_dir / "layout.json").exists()


def test_put_layout_frame_variant_sparse_roundtrip(client, assets_dir):
    import json

    layouts = client.get("/api/layout").json()
    base = {key: layouts["战斗"][key] for key in ("elements", "text_regions")}
    sparse = {"elements": {"name": {"pos": [12, 34]}}}
    assert client.put("/api/layout", json={
        "战斗": {**base, "frame_variants": {"black": sparse}},
    }).status_code == 200

    loaded = client.get("/api/layout").json()
    assert loaded["战斗"]["elements"]["name"]["pos"] != [12, 34]
    assert loaded["战斗"]["frame_variants"]["black"]["elements"]["name"]["pos"] == [12, 34]
    assert loaded["战斗"]["frame_variants"]["blue"] == base
    raw = json.loads((Path.home() / ".bwpdiy" / "layout.json").read_text(encoding="utf-8"))
    assert raw["战斗"]["frame_variants"] == {"black": sparse}


@pytest.mark.parametrize("card_type,variants", [
    ("战斗", []),
    ("战斗", {"gold": {}}),
    ("协战", {"gold": {}}),
    ("战斗", {"black": {"elements": []}}),
])
def test_put_layout_rejects_invalid_frame_variants(client, assets_dir, card_type, variants):
    layouts = client.get("/api/layout").json()
    base = {key: layouts[card_type][key] for key in ("elements", "text_regions")}
    before = (Path.home() / ".bwpdiy" / "layout.json").read_bytes()
    response = client.put("/api/layout", json={
        card_type: {**base, "frame_variants": variants},
    })
    assert response.status_code == 422
    assert (Path.home() / ".bwpdiy" / "layout.json").read_bytes() == before


def test_put_layout_partial_types(client, assets_dir):
    """允许只提交部分类型；固定默认值不落盘，读取时从包内默认完整补齐。"""
    before = client.get("/api/layout").json()
    r = client.put("/api/layout", json={"战斗": before["战斗"]})
    assert r.status_code == 200 and r.json()["ok"]
    assert list(client.get("/api/layout").json()) == list(before)
    raw = json.loads((Path.home() / ".bwpdiy" / "layout.json").read_text(encoding="utf-8"))
    assert raw == {}
    assert client.get("/api/layout").json() == before


def test_put_layout_entity_section(client, assets_dir):
    layouts = client.get("/api/layout").json()
    entity = layouts["对局式神"]
    assert set(entity) == {"version", "art_window", "elements"}
    assert entity["version"] == 2
    entity["elements"]["level"]["pos"] = [30, 88]
    entity["art_window"]["offset_y"] = 2
    assert client.put("/api/layout", json={"对局式神": entity}).status_code == 200
    assert client.get("/api/layout").json()["对局式神"] == entity
    before = (Path.home() / ".bwpdiy" / "layout.json").read_bytes()
    assert client.put("/api/layout", json={"对局式神": {"elements": []}}).status_code == 422
    assert (Path.home() / ".bwpdiy" / "layout.json").read_bytes() == before


@pytest.mark.parametrize("patch", [
    {"version": 1}, {"version": 2.0}, {"version": True}, {"art_window": []},
    {"art_window": {"center": [48], "width": 84, "height": 132,
                    "frame_center": True, "offset_y": 0}},
    {"art_window": {"center": [48, 72], "width": 0, "height": 132,
                    "frame_center": True, "offset_y": 0}},
    {"art_window": {"center": [48, 72], "width": 8001, "height": 8000,
                    "frame_center": True, "offset_y": 0}},
    {"art_window": {"center": [48, 72], "width": 8000.50001, "height": 7999.5,
                    "frame_center": True, "offset_y": 0}},
    {"art_window": {"center": [48, 72], "width": 84, "height": 132,
                    "frame_center": 1, "offset_y": 0}},
    {"art_window": {"center": [48, 72], "width": 84, "height": 132,
                    "frame_center": True, "offset_y": "2"}},
])
def test_put_layout_rejects_invalid_entity_window(client, assets_dir, patch):
    entity = client.get("/api/layout").json()["对局式神"]
    entity.update(patch)
    before = (Path.home() / ".bwpdiy" / "layout.json").read_bytes()
    response = client.put("/api/layout", json={"对局式神": entity})
    assert response.status_code == 422
    assert (Path.home() / ".bwpdiy" / "layout.json").read_bytes() == before


@pytest.mark.parametrize("element", ["energy", "countdown", "defeated"])
def test_put_layout_rejects_invalid_counter_font_size(client, element):
    entity = client.get("/api/layout").json()["对局式神"]
    entity["elements"][element]["font_size"] = 0
    before = (Path.home() / ".bwpdiy" / "layout.json").read_bytes()
    response = client.put("/api/layout", json={"对局式神": entity})
    assert response.status_code == 422
    assert "font_size" in response.json()["detail"]
    assert (Path.home() / ".bwpdiy" / "layout.json").read_bytes() == before


def test_field_portrait_layout_section_and_preview(client):
    layouts = client.get("/api/layout").json()
    field = layouts["幻境小图"]
    assert set(field["elements"]) == {"duo_frame", "durability"}
    field["elements"]["duo_frame"]["back_size"] = 108
    assert client.put("/api/layout", json={"幻境小图": field}).status_code == 200
    base = client.post("/api/field-portrait-preview", json={"durability": 5})
    assert base.status_code == 200 and base.headers["content-type"] == "image/png"
    assert "x-crop-offset" in base.headers
    minimal = client.post("/api/field-portrait-preview", json={
        "durability": 5, "icon": False, "number": False, "glow": False})
    assert minimal.status_code == 200 and minimal.content != base.content
    assert client.post("/api/field-portrait-preview", json={
        "durability": 5, "glow": "off"}).status_code == 422
    moved = client.post("/api/field-portrait-preview", json={
        "durability": 5, "layout": field})
    assert moved.status_code == 200
    changed = json.loads(json.dumps(field))
    changed["elements"]["durability"]["pos"] = [125, 120]
    response = client.post("/api/field-portrait-preview", json={
        "durability": 5, "layout": changed})
    assert response.status_code == 200 and response.content != moved.content
    assert client.put("/api/layout", json={"幻境小图": {"elements": []}}).status_code == 422


def test_put_layout_mech_section(client, assets_dir):
    """「机制」段为扁平参数映射（无 elements/text_regions），可保存并回读。"""
    layouts = client.get("/api/layout").json()
    assert "机制" in layouts  # 缺段时 load_layouts 已补齐包内默认
    layouts["机制"]["text_size"] = 28
    assert client.put("/api/layout", json=layouts).status_code == 200
    assert client.get("/api/layout").json()["机制"]["text_size"] == 28
    # 机制段形状非法（非对象）拒绝且不动文件
    before = (Path.home() / ".bwpdiy" / "layout.json").read_bytes()
    r = client.put("/api/layout", json={"机制": "不是对象"})
    assert r.status_code == 422
    assert (Path.home() / ".bwpdiy" / "layout.json").read_bytes() == before


def test_mech_layout_preview(client):
    """布局设置「机制」页预览端点：三框逐次渲染 PNG；badge 仅 seal 保留不报错；
    layout 可显式覆盖，缺省用已保存「机制」段。"""
    for frame in ("invocation", "skill", "seal"):
        r = client.post("/api/mech-preview", json={
            "frame": frame,
            "mechanism": {"name": "示例", "text": "获得[[迅捷]]。", "badge": "bless"},
            "layout": {"text_size": 24},
        })
        assert r.status_code == 200 and r.headers["content-type"] == "image/png"
        assert r.content[:8] == b"\x89PNG\r\n\x1a\n"
        # 实际文本块矩形随响应头返回（GUI 浅绿轮廓数据源）：4 个整数、宽高为正
        rect = [int(v) for v in r.headers["x-text-rect"].split(",")]
        assert len(rect) == 4 and rect[2] > 0 and rect[3] > 0
    # 缺省 mechanism/layout 也能渲染（内置示例 + 已保存机制段）
    r = client.post("/api/mech-preview", json={"frame": "skill"})
    assert r.status_code == 200
    assert client.post("/api/mech-preview", json={"frame": "unknown"}).status_code == 400
    r = client.post("/api/mech-preview", json={"frame": "skill", "layout": "bad"})
    assert r.status_code == 400


def test_entity_layout_preview(client):
    body = {
        "card": {"type": "形态", "name": "样例"},
        "state": {"level": 3, "level_color": "cyan", "power": 2,
                  "health": 5, "combat_power": -1, "shield": 4},
    }
    response = client.post("/api/entity-preview", json=body)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert "x-crop-offset" in response.headers
    entity_layout = client.get("/api/layout").json()["对局式神"]
    assert client.post("/api/entity-preview",
                       json={**body, "layout": entity_layout}).status_code == 200
    assert client.post("/api/entity-preview",
                       json={**body, "layout": "bad"}).status_code == 422




@pytest.mark.parametrize("size", [
    {"width": 0},
    {"height": -1},
    {"width": "200"},
    {"width": 200, "height": 100},
])
def test_entity_preview_rejects_invalid_native_size(client, size):
    body = {
        "card": {"type": "式神", "name": "尺寸样例"},
        "state": {"level": 2, "power": 12, "health": 34},
        **size,
    }
    response = client.post("/api/entity-preview", json=body)
    assert response.status_code == 422
    assert "渲染失败" in response.json()["detail"]


def test_entity_layout_preview_forces_packaged_sample_art(client, tmp_path):
    from PIL import Image
    outside = tmp_path / "outside.png"
    Image.new("RGB", (32, 32), "red").save(outside)
    body = {"card": {"type": "式神", "name": "样例"}, "state": {}}
    baseline = client.post("/api/entity-preview", json=body)
    hostile = {
        "card": {"type": "式神", "name": "样例", "_base_dir": str(tmp_path),
                 "_private": "discard",
                 "artwork": {"images": [{"path": str(outside.resolve())}]}},
        "state": {},
    }
    response = client.post("/api/entity-preview", json=hostile)
    assert response.status_code == 200
    assert response.content == baseline.content


def test_put_layout_backup(client, assets_dir):
    """二次 PUT 前旧文件留 layout.json.bak。"""
    layouts = client.get("/api/layout").json()
    assert client.put("/api/layout", json=layouts).status_code == 200
    bak = Path.home() / ".bwpdiy" / "layout.json.bak"
    assert bak.is_file()
    assert not (Path.home() / ".bwpdiy" / "layout.json.tmp").exists()


@pytest.mark.parametrize("bad", [
    {},  # 空布局视同误操作
    {"战斗": "不是对象"},
    {"战斗": {"elements": {}}},  # 缺 text_regions
    {"战斗": {"text_regions": {}}},  # 缺 elements
])
def test_put_layout_invalid_shape(client, assets_dir, bad):
    before = (Path.home() / ".bwpdiy" / "layout.json").read_bytes()
    r = client.put("/api/layout", json=bad)
    assert r.status_code == 422
    assert (Path.home() / ".bwpdiy" / "layout.json").read_bytes() == before  # 校验失败不得动文件


def test_preview_png_and_crop_offset(client):
    from io import BytesIO
    from PIL import Image
    from bwpdiy.render.layout import load_layouts, get_type_layout

    card_type = "战斗"
    tl = get_type_layout(load_layouts(client.app.state.assets_dir), card_type)
    r = client.post("/api/preview", json={"type": card_type, "layout": tl})
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    img = Image.open(BytesIO(r.content))
    assert 511 <= img.height <= 512 and img.width < 512
    ox, oy = (int(v) for v in r.headers["x-crop-offset"].split(","))
    assert oy >= 0 and oy + img.height <= 512 and ox + img.width <= 512


def test_preview_bad_type(client):
    r = client.post("/api/preview", json={"type": "不存在", "layout": {"elements": {}, "text_regions": {}}})
    assert r.status_code == 400


def _battle_layout(client):
    from bwpdiy.render.layout import load_layouts, get_type_layout
    return get_type_layout(load_layouts(client.app.state.assets_dir), "战斗")


def test_preview_card_override(client):
    """body.card 覆盖样卡指定字段：嵌套 artwork 不丢、样卡全局不被污染。"""
    tl = _battle_layout(client)
    base = client.post("/api/preview", json={"type": "战斗", "layout": tl})
    assert base.status_code == 200
    r = client.post("/api/preview", json={
        "type": "战斗", "layout": tl,
        "card": {"name": "测试异名", "shield+": -2, "description": "改后的描述文本。"}})
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.content != base.content  # 覆盖生效
    again = client.post("/api/preview", json={"type": "战斗", "layout": tl})
    assert again.content == base.content  # SAMPLE_CARDS 未被污染（artwork 深拷贝）


def test_preview_card_override_artwork_merge(client):
    """覆盖 artwork 子键时与其余 artwork 键合并而非整体替换。"""
    tl = _battle_layout(client)
    r = client.post("/api/preview", json={
        "type": "战斗", "layout": tl, "card": {"artwork": {"offset_x": 20}}})
    assert r.status_code == 200  # images 列表仍在，渲染不丢卡图


def test_preview_card_override_invalid(client):
    tl = _battle_layout(client)
    r = client.post("/api/preview", json={"type": "战斗", "layout": tl, "card": "不是对象"})
    assert r.status_code == 400


def test_samples_api(client):
    """GET /api/samples：六类型样卡字段（剥内部键），供 GUI 内容输入框预填。"""
    r = client.get("/api/samples")
    assert r.status_code == 200
    samples = r.json()
    assert set(samples) == {"式神", "战斗", "法术", "形态", "幻境", "协战"}
    battle = samples["战斗"]
    assert battle["name"] == "义道" and battle["shield+"] == 2
    assert "_base_dir" not in battle and "artwork" not in battle




# --- 编辑器静态 JS 纯函数测试（node 驱动：抽取函数源码 + 桩驱动运行） ---
# 布局设置 tab 自 layout.html 迁入 editor.html，被测函数名保持不变

NODE = shutil.which("node")
EDITOR_HTML = Path(__file__).resolve().parent.parent / "bwpdiy" / "web" / "static" / "editor.html"


def _script() -> str:
    html = EDITOR_HTML.read_text(encoding="utf-8")
    scripts = []
    for chunk in html.split('<script src="')[1:]:
        src = chunk.split('"', 1)[0]
        scripts.append((EDITOR_HTML.parent / src).read_text(encoding="utf-8"))
    assert scripts, "editor.html 必须按依赖顺序引用静态脚本"
    return "\n".join(scripts)


def _extract_js(script: str, decl: str) -> str:
    """按花括号配对从内嵌脚本中抽取一个声明（函数/const 对象字面量）。"""
    start = script.index(decl)
    brace = script.index(") {", start) + 2 if decl.startswith("function ") \
        else script.index("{", start)
    depth = 0
    for i in range(brace, len(script)):
        if script[i] == "{":
            depth += 1
        elif script[i] == "}":
            depth -= 1
            if depth == 0:
                return script[start:i + 1]
    raise AssertionError(f"{decl} 花括号不配对")


def _run_node(tmp_path, driver: str):
    import subprocess
    src = tmp_path / "driver.js"
    src.write_text(driver, encoding="utf-8")
    r = subprocess.run([NODE, str(src)], capture_output=True, text=True,
                       encoding="utf-8")  # node 输出 UTF-8；默认 locale(GBK) 解码中文会炸
    assert r.returncode == 0, r.stderr
    assert "OK" in r.stdout


@pytest.mark.skipif(NODE is None, reason="node 不可用")
def test_field_portrait_options_share_one_row(tmp_path):
    script = _script()
    declaration = "function fieldPortraitOptions(div, portrait, setOption)"
    assert declaration in script
    group = _extract_js(script, declaration)
    select = _extract_js(script, "function selRowC(div, label, opts, val, set, map = null)")
    check = _extract_js(script, "function checkRowC(div, label, val, set)")
    driver = f"""
const assert = require('node:assert');
function element(tag) {{
  return {{tag, children: [], textContent: '',
    appendChild(child) {{
      this.children.push(child);
      if (tag === 'select' && child.selected) this.value = child.value;
    }}}};
}}
const document = {{createElement: element}};
{select}
{check}
{group}
const div = element('div');
const updates = [];
fieldPortraitOptions(div, {{icon: false, number: true, glow: false}},
  (key, value) => updates.push([key, value]));
assert.strictEqual(div.children.length, 1);
const row = div.children[0];
assert.strictEqual(row.id, 'c-field-portrait-options');
assert.strictEqual(row.children.length, 3);
assert.deepStrictEqual(row.children.map(label => label.textContent.trim()),
  ['幻境图标', '耐久数值', '紫光泛光']);
assert.strictEqual(row.children[0].children[0].checked, false);
assert.strictEqual(row.children[1].children[0].checked, true);
const glow = row.children[2].children[0];
assert.strictEqual(glow.type, 'checkbox');
assert.strictEqual(glow.checked, false);
glow.checked = true;
glow.onchange();
assert.deepStrictEqual(updates, [['glow', true]]);
console.log('OK');
"""
    _run_node(tmp_path, driver)






































@pytest.mark.skipif(NODE is None, reason="node 不可用")
def test_save_response_cannot_overwrite_new_selection_or_later_edits(tmp_path):
    """慢保存响应不得改写已切换卡牌；保存后的新编辑仍保持未保存状态。"""
    save = _extract_js(_script(), "async function saveCard()")
    driver = f"""
const assert = require('node:assert');
let selectSeq = 0, contentRev = 0, pendingStorageWrites = 0;
let curProject = 'P', curCard = 'A', formData = {{name: 'A'}}, cardData = null, cDirty = true;
const cStatusEl = {{textContent: ''}};
let resolveFetch, reloads = 0, metadataRefreshes = 0;
function askBusy() {{ return false; }}
function storageBusy() {{ return false; }}
function guiDebug() {{}}
function validateCardJS() {{ return []; }}
function ensureBattleState() {{}}
function scheduleBattlePreview() {{}}
function battleRenderCard() {{ return formData; }}
async function confirmFallbackNaming() {{ return true; }}
function deepCopy(value) {{ return JSON.parse(JSON.stringify(value)); }}
function enc(value) {{ return value; }}
function fetch() {{ return new Promise(resolve => {{ resolveFetch = resolve; }}); }}
function showFormErrors() {{}}
function resetUndo() {{ throw new Error('旧响应不得重置撤回栈'); }}
async function loadCards() {{ reloads++; }}
async function loadProjectIds() {{ metadataRefreshes++; }}
const document = {{getElementById: () => null}};
{save}
(async () => {{
  const first = saveCard();
  while (!resolveFetch) await Promise.resolve();
  selectSeq++; curCard = 'B'; formData = {{name: 'B'}};
  resolveFetch({{ok: true, json: async () => ({{stem: 'A', updated: [], id: '10510101'}})}});
  assert.strictEqual(await first, true);
  assert.strictEqual(curCard, 'B');
  assert.strictEqual(formData.name, 'B');
  assert.strictEqual(cardData, null);
  assert.strictEqual(cDirty, true);
  assert.strictEqual(reloads, 0);

  selectSeq = 0; contentRev = 0; curCard = 'A'; formData = {{name: 'A'}};
  cardData = null; cDirty = true; resolveFetch = null;
  const second = saveCard();
  while (!resolveFetch) await Promise.resolve();
  contentRev++;  // 模拟写盘在途时键盘继续编辑
  resolveFetch({{ok: true, json: async () => ({{stem: 'A', updated: [], id: '10510101'}})}});
  assert.strictEqual(await second, true);
  assert.deepStrictEqual(cardData, {{name: 'A', id: '10510101'}});
  assert.strictEqual(formData.id, '10510101');  // 仅在途改其他字段也须记录最终 ID
  assert.strictEqual(cDirty, true);
  assert.strictEqual(reloads, 0);
  assert.strictEqual(metadataRefreshes, 1);
  assert.ok(cStatusEl.textContent.includes('仍未保存'));

  selectSeq = 0; contentRev = 0; curCard = 'A'; formData = {{name: 'A'}};
  cardData = null; cDirty = true; resolveFetch = null;
  const third = saveCard();
  while (!resolveFetch) await Promise.resolve();
  formData.id = '手动02'; contentRev++;
  resolveFetch({{ok: true, json: async () => ({{stem: 'A', updated: [], id: '10510101'}})}});
  assert.strictEqual(await third, true);
  assert.strictEqual(formData.id, '手动02');  // 用户已改 ID 不被旧保存响应覆盖
  assert.deepStrictEqual(cardData, {{name: 'A', id: '10510101'}});
  assert.strictEqual(cDirty, true);
  assert.strictEqual(metadataRefreshes, 2);
  console.log('OK');
}})().catch(e => {{ console.error(e); process.exit(1); }});
"""
    _run_node(tmp_path, driver)


@pytest.mark.skipif(NODE is None, reason="node 不可用")
def test_active_input_blocks_form_rebuild_and_write_tracking_excludes_preview(tmp_path):
    """键盘路径也不能销毁活动输入框；预览请求不计入写盘交互锁。"""
    script = _script()
    build_card = _extract_js(script, "function buildForm()")
    build_mech = _extract_js(script, "function buildMechForm()")
    tracks = _extract_js(script, "function tracksStorageWrite(args)")
    driver = f"""
const assert = require('node:assert');
let activeAsk = {{title: '新版本'}};
{build_card}
{build_mech}
{tracks}
buildForm();
buildMechForm();  // 活动输入时提前返回，无需访问/清空 DOM
assert.strictEqual(tracksStorageWrite(['/api/preview', {{method: 'POST'}}]), false);
assert.strictEqual(tracksStorageWrite(['/api/entity-preview', {{method: 'POST'}}]), false);
assert.strictEqual(tracksStorageWrite(['/api/client-log', {{method: 'POST'}}]), false);
assert.strictEqual(tracksStorageWrite(['/api/projects/P/cards/A', {{method: 'PUT'}}]), true);
assert.strictEqual(tracksStorageWrite(['/api/projects/P/cards/A/artwork?x=1', {{method: 'POST'}}]), true);
console.log('OK');
"""
    _run_node(tmp_path, driver)




@pytest.mark.skipif(NODE is None, reason="node 不可用")
def test_unsaved_and_naming_guards_await_session_confirm(tmp_path):
    """异步自定义弹窗的取消结果必须阻止切换与保存，不能按 Promise 真值放行。"""
    script = _script()
    discard = _extract_js(script, "async function confirmDiscard()")
    naming = _extract_js(script, "async function confirmFallbackNaming()")
    driver = f"""
const assert = require('node:assert');
let cDirty = true, mDirty = false, curMech = null;
const formData = {{id: '', version_date: '20261027'}}, mechForm = null;
function confirm() {{ throw new Error('不应再调用原生 confirm'); }}
function askBusy() {{ return false; }}
function storageBusy() {{ return false; }}
async function sessionConfirm(message, kind) {{ return kind === 'naming'; }}
{discard}
{naming}
(async () => {{
  assert.strictEqual(await confirmDiscard(), false);
  assert.strictEqual(await confirmFallbackNaming(), true);
  console.log('OK');
}})().catch(e => {{ console.error(e); process.exit(1); }});
"""
    _run_node(tmp_path, driver)


@pytest.mark.skipif(NODE is None, reason="node 不可用")
def test_shutdown_tool_checks_all_unsaved_state_and_closes(tmp_path):
    """退出按钮：任一编辑区有修改都先确认；取消不发请求，确认后关闭服务与标签页。"""
    script = _script()
    functions = "\n".join(_extract_js(script, decl) for decl in (
        "function hasUnsavedChanges()",
        "async function shutdownTool()",
    ))
    driver = f"""
const assert = require('node:assert');
let dirty = false, singleDirty = true, cDirty = false, mDirty = false;
let manualShutdown = false, allowExit = false, confirmCalls = 0, closeCalls = 0;
const requests = [], alerts = [];
const button = {{disabled: false}};
const document = {{getElementById: id => button}};
const window = {{close() {{ closeCalls++; }}}};
async function sessionConfirm(message, kind) {{
  confirmCalls++;
  assert.strictEqual(kind, 'unsaved');
  return allowExit;
}}
async function fetch(url, options) {{
  requests.push({{url, options}});
  return {{ok: true}};
}}
{functions}
(async () => {{
  await shutdownTool();
  assert.strictEqual(confirmCalls, 1);
  assert.strictEqual(requests.length, 0);
  assert.strictEqual(closeCalls, 0);
  assert.strictEqual(button.disabled, false);
  allowExit = true;
  await shutdownTool();
  assert.strictEqual(requests.length, 1);
  assert.strictEqual(requests[0].url, '/api/shutdown');
  assert.strictEqual(requests[0].options.method, 'POST');
  assert.strictEqual(closeCalls, 1);
  assert.strictEqual(manualShutdown, true);
  assert.strictEqual(button.disabled, true);
  console.log('OK');
}})().catch(e => {{ console.error(e); process.exit(1); }});
"""
    _run_node(tmp_path, driver)












@pytest.mark.skipif(NODE is None, reason="node 不可用")
def test_backup_drop_and_import_errors(tmp_path):
    import subprocess
    script = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('node:assert');
const handlers = {}, elements = {};
let reads = 0, unsaved = true;
const messages = [];
function element(id) {
  if (!elements[id]) elements[id] = {value: '', classList: {toggle() {}}, click() {}};
  return elements[id];
}
const context = {
  document: {getElementById: element},
  window: {addEventListener: (type, handler) => { handlers[type] = handler; }},
  alert: message => messages.push(message),
  tutorialMode: false, askBusy: () => false, storageBusy: () => false,
  hasUnsavedChanges: () => unsaved, confirm: () => false,
};
vm.createContext(context);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), context);
const file = {size: 20, text: async () => { reads += 1; return '{'; }};
(async () => {
  await context.importDesktopBackupFile(file);
  assert(messages[0].includes('未保存'));
  assert.strictEqual(reads, 0, '未保存时不得读取文件');
  unsaved = false;
  await context.importDesktopBackupFile(file);
  assert.strictEqual(reads, 1);
  assert(messages.at(-1).includes('JSON'));
  let prevented = false;
  await handlers.drop({preventDefault: () => { prevented = true; },
    dataTransfer: {types: ['Files'], files: [file]}});
  assert(prevented);
  assert.strictEqual(reads, 2, '拖拽必须复用按钮导入');
  assert.strictEqual(messages.length, 3);
})().catch(error => { console.error(error); process.exit(1); });
"""
    source = Path(__file__).parent.parent / "bwpdiy/web/static/editor-backup.js"
    result = subprocess.run(
        [NODE, "-e", script, str(source)],
        capture_output=True, text=True, encoding="utf-8", timeout=10)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(NODE is None, reason="node 不可用")
def test_js_constants_parity_with_python(tmp_path):
    """editor.html 的共享常量与 Python 两侧（store/schema.py、render/badges.py）对账。

    JS 是第三份拷贝（Python 两侧已有 test_stat_matrix_parity_with_render 对账），
    漂移时本测试显式失败而非静默。
    """
    script = _script()
    start = script.index("const TYPES =")
    end = script.index(";", script.index("const EVOLVE_TYPES =")) + 1
    consts = script[start:end]
    driver = consts + """
console.log(JSON.stringify({
  TYPES, FACTIONS, RARITIES, LEVELS, STATS_BY_TYPE, SIGNED_STATS,
  STAT_MATRIX, NONNEG_TYPES: [...NONNEG_TYPES], EVOLVE_TYPES: [...EVOLVE_TYPES],
}));
"""
    import json
    import subprocess
    src = tmp_path / "driver.js"
    src.write_text(driver, encoding="utf-8")
    r = subprocess.run([NODE, str(src)], capture_output=True, text=True,
                       encoding="utf-8")
    assert r.returncode == 0, r.stderr
    js = json.loads(r.stdout)

    from bwpdiy.render.badges import _STAT_MATRIX
    from bwpdiy.store import schema

    assert js["TYPES"] == list(schema.CARD_TYPES)
    assert js["FACTIONS"] == list(schema.FACTIONS)
    assert js["FACTIONS"] == ["红莲", "紫岩", "青岚", "苍叶", "无相"]
    assert js["RARITIES"] == list(schema.RARITIES)
    assert js["LEVELS"] == list(schema.LEVELS)
    assert js["STATS_BY_TYPE"] == {k: list(v) for k, v in schema._STATS_BY_TYPE.items()}
    assert js["SIGNED_STATS"] == list(schema._SIGNED_STATS)
    assert sorted(js["EVOLVE_TYPES"]) == sorted(schema._EVOLVE_TYPES)
    # STAT_MATRIX 的 (type, field) 键集与 render 矩阵一致；标签值非空
    js_keys = {(t, f) for t, fields in js["STAT_MATRIX"].items() for f in fields}
    assert js_keys == set(_STAT_MATRIX)
    assert all(label for fields in js["STAT_MATRIX"].values() for label in fields.values())
    # 非负类型 = 矩阵中 plain（无符号）类型
    plain_types = {t for (t, _f), mode in _STAT_MATRIX.items() if mode == "plain"}
    assert sorted(js["NONNEG_TYPES"]) == sorted(plain_types)


@pytest.mark.skipif(NODE is None, reason="node 不可用")
def test_js_validate_reinforce_whitelist(tmp_path):
    """validateCardJS 白名单对齐新 schema：协战允许 shikigami1/shikigami2、拒绝 shikigami。"""
    script = _script()
    end = script.index(";", script.index("const FRAME_VARIANT_TYPES =")) + 1
    consts = script[script.index("const TYPES ="):end]
    validate = _extract_js(script, "function validateCardJS(d)")
    driver = f"""
const assert = require('node:assert');
{consts}
{validate}
const ok = {{type: '协战', name: '共鸣', level: 1, rarity: 'R',
             shikigami1: '甲', shikigami2: '乙', description: ''}};
assert.deepStrictEqual(validateCardJS(ok), []);
const withOld = {{...ok, shikigami: '甲'}};
assert.ok(validateCardJS(withOld).some(e => e.includes('shikigami') && e.includes('白名单')));
assert.ok(validateCardJS({{...ok, shikigami1: 3}}).some(e => e.includes('shikigami1')));
assert.deepStrictEqual(validateCardJS({{...ok, duo_frame: true}}), []);  // 协战双式神框开关
assert.ok(validateCardJS({{...ok, duo_frame: '是'}}).some(e => e.includes('duo_frame')));
const battle = {{type: '战斗', name: '斩', level: 2, rarity: 'R', shikigami: '甲',
                'power+': 1, 'shield+': 1, description: ''}};
assert.deepStrictEqual(validateCardJS(battle), []);
assert.deepStrictEqual(validateCardJS({{...battle, token: true}}), []);
assert.deepStrictEqual(validateCardJS({{...battle, token: false}}), []);
assert.ok(validateCardJS({{...battle, token: 1}}).some(e => e.includes('token')));
assert.ok(validateCardJS({{...ok, token: true}}).some(e => e.includes('token') && e.includes('白名单')));
assert.ok(validateCardJS({{...battle, duo_frame: true}}).some(e => e.includes('白名单')));
assert.ok(validateCardJS({{...battle, shikigami1: '甲'}}).some(e => e.includes('白名单')));
assert.ok(validateCardJS({{...battle, name: ''}}).some(e => e.includes('name')));
// 单卡布局覆盖段：形状校验（合法稀疏覆盖通过；畸形 422 口径报错）
assert.deepStrictEqual(validateCardJS({{...battle, layout: {{elements: {{name: {{pos: [1, 2]}}}},
                                        text_regions: {{desc: {{width: 300}}}}}}}}), []);
assert.ok(validateCardJS({{...battle, layout: 'junk'}}).some(e => e.includes('layout')));
assert.ok(validateCardJS({{...battle, layout: {{junk: {{}}}}}}).some(e => e.includes('layout.junk')));
assert.ok(validateCardJS({{...battle, layout: {{elements: {{name: 'x'}}}}}}).some(e => e.includes('layout.elements')));
console.log("OK");
"""
    _run_node(tmp_path, driver)
























@pytest.mark.skipif(NODE is None, reason="node 不可用")
def test_layout_preview_slow_success_rechecks_seq_and_defers_status(tmp_path):
    """慢成功响应在 blob/onload 过期时均丢弃；有效图片加载后才更新状态文字。"""
    handler = _extract_js(_script(), "async function handleLayoutPreviewResponse(r, seq)")
    driver = f"""
const assert = require('node:assert');
let previewSeq = 1, cardLayoutMode = false, singleDirty = false, dirty = false;
let fieldLayoutMode = false, entityLayoutMode = false;
const statusEl = {{textContent: '当前状态'}};
const currentImage = {{id: 'current'}};
let previewImg = currentImage, previewOffset = [7, 8], draws = 0;
const canvas = {{width: 20, height: 30, style: {{width: '20px', height: '30px'}}}};
const images = [], created = [], revoked = [];
class Image {{
  constructor() {{ this.naturalWidth = 64; this.naturalHeight = 96; images.push(this); }}
  set src(value) {{ this._src = value; }}
  get src() {{ return this._src; }}
}}
const URL = {{createObjectURL: blob => {{ created.push(blob); return 'blob:' + created.length; }},
             revokeObjectURL: url => revoked.push(url)}};
function draw() {{ draws++; }}
function successResponse(blob) {{
  return {{ok: true, headers: {{get: () => '1,2'}}, blob: async () => blob}};
}}
{handler}
(async () => {{
  let releaseBlob;
  const slow = {{ok: true, headers: {{get: () => '1,2'}},
    blob: () => new Promise(resolve => {{ releaseBlob = resolve; }})}};
  const pending = handleLayoutPreviewResponse(slow, 1);
  previewSeq++;
  releaseBlob({{id: 'stale-blob'}});
  await pending;
  assert.deepStrictEqual(created, []);
  assert.strictEqual(statusEl.textContent, '当前状态');
  assert.strictEqual(previewImg, currentImage);
  assert.deepStrictEqual(previewOffset, [7, 8]);
  assert.strictEqual(canvas.width, 20);

  previewSeq = 2;
  statusEl.textContent = '等待旧图片';
  await handleLayoutPreviewResponse(successResponse({{id: 'stale-onload'}}), 2);
  assert.strictEqual(statusEl.textContent, '等待旧图片');
  assert.deepStrictEqual(created, [{{id: 'stale-onload'}}]);
  previewSeq++;
  statusEl.textContent = '新请求状态';
  images[0].onload();
  assert.strictEqual(statusEl.textContent, '新请求状态');
  assert.strictEqual(previewImg, currentImage);
  assert.deepStrictEqual(previewOffset, [7, 8]);
  assert.strictEqual(canvas.width, 20);
  assert.deepStrictEqual(revoked, ['blob:1']);
  assert.strictEqual(draws, 0);

  previewSeq = 3;
  statusEl.textContent = '等待有效图片';
  await handleLayoutPreviewResponse(successResponse({{id: 'current'}}), 3);
  assert.strictEqual(statusEl.textContent, '等待有效图片');
  images[1].onload();
  assert.strictEqual(statusEl.textContent, '');
  assert.strictEqual(previewImg, images[1]);
  assert.deepStrictEqual(previewOffset, [1, 2]);
  assert.strictEqual(canvas.width, 64);
  assert.strictEqual(canvas.height, 96);
  assert.strictEqual(draws, 1);
  console.log('OK');
}})().catch(e => {{ console.error(e); process.exit(1); }});
"""
    _run_node(tmp_path, driver)


@pytest.mark.skipif(NODE is None, reason="node 不可用")
def test_entity_art_is_persistent_but_stats_stay_temporary(tmp_path):
    """小卡卡图读取并写回 entity_art；对局数值修改仍不写卡牌、不置脏。"""
    script = _script()
    functions = "\n".join(_extract_js(script, decl) for decl in (
        "function battleStyles(card)",
        "function makeEntityState(card)",
        "function syncBattleFormField(key)",
        "function setBattleEntityField(key, value)",
    ))
    driver = f"""
const assert = require('node:assert');
const ENTITY_LEVELS = [0, 1, 2, 3];
const LEVEL_COLOR_VALUES = new Set(['yellow', 'cyan', 'purple', 'red', 'blue', 'brown']);
const FRAME_VARIANT_VALUES = new Set(['norm', 'blue', 'black', 'red']);
const STAT_VALUE_COLOR_VALUES = new Set(['red', 'green', 'purple']);
const cards = {{shikigami: [{{name: '基础式神', power: 3, health: 4}},
  {{name: '极值式神', power: 9999999999, health: 9999999999}}], cards: []}};
let battleEntityState = null, battleCardState = null;
let cDirty = false;
let scheduled = 0, artEdits = 0;
function scheduleBattlePreview() {{ scheduled++; }}
function afterMouseEdit(channel) {{ assert.strictEqual(channel, 'entity'); cDirty = true; artEdits++; }}
{functions}
assert(battleStyles({{type: '式神'}}).includes('entity'));
assert(battleStyles({{type: '形态'}}).includes('entity'));
assert(battleStyles({{type: '法术', evolve: true}}).includes('entity'));
assert(!battleStyles({{type: '战斗'}}).includes('entity'));
const source = {{type: '法术', evolve: true, shikigami: '基础式神', 'power+': 2, 'health+': -1,
                level: 2, level_color: 'cyan', frame_variant: 'red', power: -2, health: 5.5,
                combat_power: 8, shield: 9, art_scale: 7, power_color: 'green',
                entity_art: {{offset_x: 4, offset_y: -2, scale: 1.5, rotate: 15}}}};
let formData = source;
const state = makeEntityState(source);
battleEntityState = state;
assert.deepStrictEqual([state.level, state.level_color, state.frame_variant, state.power, state.health,
                        state.combat_power, state.shield, state.art_scale,
                        state.art_offset_x, state.art_offset_y, state.art_rotate],
                       [2, 'cyan', 'red', 5, 3, 0, 0, 1.5, 4, -2, 15]);
assert.strictEqual(state.power_color, 'green');
assert.strictEqual(state.energy, null);
assert.strictEqual(state.countdown, null);
assert.strictEqual(state.defeated_countdown, null);
const fallback = makeEntityState({{type: '式神', level: 4, level_color: 'bad', frame_variant: 'bad', power: 3, health: 4}});
assert.deepStrictEqual([fallback.level, fallback.level_color, fallback.frame_variant, fallback.power, fallback.health,
                        fallback.art_scale, fallback.art_rotate], [1, 'yellow', 'norm', 3, 4, 1, 0]);
assert.deepStrictEqual(makeEntityState({{type: '形态', shikigami: '基础式神', power: 2, health: 5}}).power, 2);
const awakenedForm = makeEntityState({{type: '形态', evolve: true, shikigami: '基础式神',
                                       power: 9, health: 9}});
assert.deepStrictEqual([awakenedForm.power, awakenedForm.health], [3, 4]);
const awakenedCombat = makeEntityState({{type: '战斗', evolve: true, shikigami: '基础式神',
                                         'power+': 9, 'shield+': 9}});
assert.deepStrictEqual([awakenedCombat.power, awakenedCombat.health], [3, 4]);
const negative = makeEntityState({{type: '法术', evolve: true, shikigami: '基础式神',
                                   'power+': -9, 'health+': -9}});
assert.deepStrictEqual([negative.power, negative.health], [0, 0]);
const capped = makeEntityState({{type: '法术', evolve: true, shikigami: '极值式神',
                                 'power+': 1, 'health+': 1}});
assert.deepStrictEqual([capped.power, capped.health], [9999999999, 9999999999]);
assert.strictEqual(makeEntityState({{type: '式神', level: 0}}).level, 0);
setBattleEntityField('power', 4);
assert(state.power === 4 && cDirty === false && scheduled === 1);
setBattleEntityField('art_offset_x', 8);
assert(state.art_offset_x === 8 && formData.entity_art.offset_x === 8);
assert(cDirty === true && artEdits === 1 && scheduled === 1);
setBattleEntityField('art_rotate', -20);
assert(formData.entity_art.rotate === -20 && state.art_rotate === -20 && artEdits === 2);
formData.frame_variant = 'blue';
syncBattleFormField('frame_variant');
assert.strictEqual(state.frame_variant, 'blue');
delete formData.frame_variant;
syncBattleFormField('frame_variant');
assert.strictEqual(state.frame_variant, 'norm');
assert(source.power === -2 && source['power+'] === 2);
console.log('OK');
"""
    _run_node(tmp_path, driver)








@pytest.mark.skipif(NODE is None, reason="node 不可用")
def test_preview_applies_latest_completed_response_during_continuous_edits(tmp_path):
    """连续编辑时显示最新已完成画面，仅逆序旧响应不得覆盖更新画面。"""
    script = _script()
    handler = _extract_js(script, "async function cHandlePreviewResponse(r, seq)")
    driver = f"""
const assert = require('node:assert');
let cPreviewSeq = 2, cPreviewAppliedSeq = 0, cPreviewUrl = 'blob:old';
const cPreviewImg = {{src: 'blob:old'}};
function setPreviewError() {{}}
const URL = {{createObjectURL: blob => blob, revokeObjectURL() {{}}}};
function success(url) {{ return {{ok: true, blob: async () => url}}; }}
{handler}
(async () => {{
  await cHandlePreviewResponse(success('blob:first'), 1);
  assert.strictEqual(cPreviewImg.src, 'blob:first');
  await cHandlePreviewResponse(success('blob:second'), 2);
  assert.strictEqual(cPreviewImg.src, 'blob:second');
  await cHandlePreviewResponse(success('blob:out-of-order'), 1);
  assert.strictEqual(cPreviewImg.src, 'blob:second');
  assert.strictEqual(cPreviewUrl, 'blob:second');
  console.log('OK');
}})().catch(e => {{ console.error(e); process.exit(1); }});
"""
    _run_node(tmp_path, driver)










@pytest.mark.skipif(NODE is None, reason="node 不可用")
def test_mouse_preview_frames_coalesce_latest_and_stay_independent(tmp_path):
    """鼠标编辑按通道合并到动画帧，执行时读取最新值且不取消其他通道。"""
    script = _script()
    functions = "\n".join(_extract_js(script, decl) for decl in (
        "const mousePreviewFrames = {art: 0, portrait: 0, entity: 0}",
        "const mousePreviewBusy = {art: false, portrait: false, entity: false}",
        "const mousePreviewQueued = {art: false, portrait: false, entity: false}",
        "function scheduleMousePreview(channel)",
        "function flushMousePreview(channel)",
        "function afterMouseEdit(channel)",
    ))
    driver = f"""
const assert = require('node:assert');
let formData = {{type: '式神', artwork: {{images: [{{offset_x: 0}}]}}}};
let battleEntityState = {{art_offset_x: 0}};
let cDirty = false, notes = 0;
let cPreviewTimer = null;
const previews = [];
const document = {{getElementById: () => null}};
function noteEdit() {{ notes++; }}
function showFormErrors() {{}}
function validateCardJS() {{ return []; }}
function ensureBattleState() {{}}
function scheduleBattlePreview() {{}}
function battleRenderCard() {{ return formData; }}
function cPreviewForm(withPortrait) {{
  previews.push({{channel: 'art', x: formData.artwork.images[0].offset_x, withPortrait}});
}}
function cPreviewPortrait(withForm) {{ previews.push({{channel: 'portrait', withForm}}); }}
function battlePreview() {{ previews.push({{channel: 'entity', x: battleEntityState.art_offset_x}}); }}
let nextFrame = 0;
const frames = new Map();
function requestAnimationFrame(fn) {{ const id = ++nextFrame; frames.set(id, fn); return id; }}
function cancelAnimationFrame(id) {{ frames.delete(id); }}
function runFrame(id) {{ const fn = frames.get(id); frames.delete(id); fn(); }}
let activeAsk = null;
{functions}
for (let i = 1; i <= 20; i++) {{
  formData.artwork.images[0].offset_x = i;
  afterMouseEdit('art');
}}
assert.strictEqual(frames.size, 1);
assert.strictEqual(previews.length, 0);
assert(cDirty && notes === 20);
runFrame(mousePreviewFrames.art);
assert.deepStrictEqual(previews, [{{channel: 'art', x: 20, withPortrait: false}}]);
assert.strictEqual(frames.size, 0);
afterMouseEdit('portrait');
scheduleMousePreview('art');
assert.strictEqual(frames.size, 2);
const artFrame = mousePreviewFrames.art;
flushMousePreview('portrait');
assert.strictEqual(frames.size, 1);
assert(frames.has(artFrame));
assert.deepStrictEqual(previews[1], {{channel: 'portrait', withForm: true}});
battleEntityState.art_offset_x = 9;
const entityNotes = notes;
afterMouseEdit('entity');
assert(cDirty && notes === entityNotes + 1);
runFrame(mousePreviewFrames.entity);
assert.deepStrictEqual(previews[2], {{channel: 'entity', x: 9}});
console.log('OK');
"""
    _run_node(tmp_path, driver)










@pytest.mark.skipif(NODE is None, reason="node 不可用")
def test_select_card_rechecks_seq_after_json(tmp_path):
    """选卡只作废旧响应，不像清空选择那样主动清图；旧 A 不得覆盖已提交的 B 表单。"""
    select = _extract_js(_script(), "async function selectCard(stem, force = false)")
    driver = f"""
const assert = require('node:assert');
let curCard = null, curProject = '项目', curMech = null, formData = null, cardData = null;
let cDirty = false, mainShiki = null, neutralMode = false, selectSeq = 0;
let cPreviewSeq = 0, cPortraitSeq = 0;
let cPreviewAppliedSeq = 0, cPortraitAppliedSeq = 0;
let cards = {{shikigami: [], cards: []}}, builds = 0, previews = 0;
const cStatusEl = {{textContent: ''}};
const cPortraitImg = {{src: 'blob:old', style: {{display: 'block'}},
  removeAttribute() {{ this.src = ''; }}}};
let cPortraitUrl = 'blob:old', subpreviewSyncs = 0;
function syncSubpreviews() {{ subpreviewSyncs++; }}
const URL = {{revokeObjectURL() {{}}}};
function confirmDiscard() {{ return true; }}
function buildCardList() {{}}
function buildMechList() {{}}
function rememberMechContext() {{}}
function listErr() {{}}
function enc(value) {{ return value; }}
function deepCopy(value) {{ return JSON.parse(JSON.stringify(value)); }}
function resetUndo() {{}}
function leaveBattlePreview() {{}}
function syncCardFrameButtons() {{}}
function buildForm() {{ builds++; }}
function cPreviewProject() {{ previews++; }}
const pending = {{}};
async function fetch(url) {{
  const stem = url.endsWith('/A') ? 'A' : 'B';
  return {{ok: true, json: () => new Promise(resolve => {{ pending[stem] = resolve; }})}};
}}
let activeAsk = null;
{select}
(async () => {{
  const a = selectCard('A');
  await Promise.resolve();
  assert.strictEqual(cPortraitImg.style.display, 'block');
  assert.strictEqual(cPortraitImg.src, 'blob:old');
  assert.strictEqual(cPortraitUrl, 'blob:old');
  assert.strictEqual(subpreviewSyncs, 0);
  while (!pending.A) await Promise.resolve();
  const b = selectCard('B');
  while (!pending.B) await Promise.resolve();
  pending.B({{type: '形态', name: 'B', power: 2, health: 3}});
  await b;
  pending.A({{type: '形态', name: 'A', power: 9, health: 9}});
  await a;
  assert.strictEqual(curCard, 'B');
  assert.strictEqual(cardData.name, 'B');
  assert.strictEqual(formData.name, 'B');
  assert.strictEqual(formData.power, 2);
  assert.strictEqual(builds, 1);
  assert.strictEqual(previews, 1);
  console.log('OK');
}})().catch(e => {{ console.error(e); process.exit(1); }});
"""
    _run_node(tmp_path, driver)































@pytest.mark.skipif(NODE is None, reason="node 不可用")
def test_integrated_export_owner_switch_cancels_download_and_unlocks(tmp_path):
    script = _script()
    functions = "\n".join(_extract_js(script, decl) for decl in (
        "function battleRequest(style, project, stem, card, state)",
        "async function exportBattlePreview()",
    ))
    driver = f"""
const assert = require('node:assert');
let battleOwner = 1, formData = {{type: '形态', name: '烈'}}, battleEntityState = {{}};
let curProject = '项目', curCard = 'stem', battleExporting = false;
function battleEnabled() {{ return battleOwner !== null; }}
const error = {{textContent: ''}}, button = {{disabled: false}};
const downloads = [];
const document = {{getElementById: id => id === 'b-error' ? error : button,
  createElement: () => ({{click() {{ downloads.push(this.download); }}}})}};
const URL = {{createObjectURL: () => 'blob:new', revokeObjectURL() {{}}}};
function deepCopy(value) {{ return JSON.parse(JSON.stringify(value)); }}
function enc(value) {{ return value; }}
function setTimeout() {{}}
let resolveFirst, requests = 0;
function fetch() {{
  requests++;
  if (requests === 1) return new Promise(resolve => {{ resolveFirst = resolve; }});
  return Promise.resolve({{ok: true, blob: async () => ({{png: 'second'}})}});
}}
{functions}
(async () => {{
  const first = exportBattlePreview();
  while (!resolveFirst) await Promise.resolve();
  battleOwner = null;
  resolveFirst({{ok: true, blob: async () => ({{png: 'first'}})}});
  assert.strictEqual(await first, false);
  assert.deepStrictEqual(downloads, []);
  assert.strictEqual(battleExporting, false);
  battleOwner = 2;
  assert.strictEqual(await exportBattlePreview(), true);
  assert.deepStrictEqual(downloads, ['烈_对局.png']);
  console.log('OK');
}})().catch(e => {{ console.error(e); process.exit(1); }});
"""
    _run_node(tmp_path, driver)


















@pytest.mark.skipif(NODE is None, reason="node 不可用")
@pytest.mark.parametrize("change_id", [False, True])
def test_upload_response_merges_id_by_field_and_preserves_other_edits(tmp_path, change_id):
    script = _script()
    build = _extract_js(script, "function buildForm()")
    ensure_art = _extract_js(script, "function ensureArtFirst(data = formData)")
    save = _extract_js(script, "async function saveCard()")
    driver = f"""
const assert = require('node:assert');
const changeId = {str(change_id).lower()};
const uploadId = changeId ? '01' : '';
let activeAsk = null, curProject = 'P', curCard = 'A', curMech = null;
let selectSeq = 0, contentRev = 0, cDirty = false;
let formData = {{type: '战斗', name: '斩', id: uploadId, shikigami: '甲', token: true,
  level: 1, rarity: 'R', description: '', artwork: {{images: [{{offset_x: 7}}]}}}};
let cardData = {{id: '', shikigami: '旧所属', artwork: {{images: [{{offset_x: 3}}]}}}};
const cStatusEl = {{textContent: ''}};
const extOptions = {{marker: false, layout: false}};
function element(tag) {{ return {{tag, children: [], style: {{}}, textContent: '', value: '',
  set innerHTML(value) {{ if (value === '') this.children = []; }},
  appendChild(child) {{ this.children.push(child); return child; }} }}; }}
const div = element('div');
const document = {{getElementById: () => div, createElement: element}};
function syncCardFrameButtons() {{}}
function infoRow() {{}}
function textRow() {{}}
function versionRows() {{}}
function levelRow() {{}}
function shikigamiRow() {{}}
function entityShikigamiRow() {{}}
function numRowC() {{}}
function artRow() {{}}
function isMainShikigami() {{ return false; }}
function portraitEligible() {{ return false; }}
function rarityOptions() {{ return ['R']; }}
function selRowC() {{}}
function checkRowC() {{}}
function showFormErrors() {{}}
function validateCardJS() {{ return []; }}
function ensureBattleState() {{}}
function scheduleBattlePreview() {{}}
function battleRenderCard() {{ return formData; }}
function battleStyles(card) {{ return ['card']; }}
function undoAll() {{}}
function undoLast() {{}}
function openExport() {{}}
function askBusy() {{ return false; }}
function storageBusy() {{ return false; }}
function guiDebug() {{}}
async function confirmFallbackNaming() {{ return true; }}
function enc(value) {{ return value; }}
function deepCopy(value) {{ return JSON.parse(JSON.stringify(value)); }}
function resetUndo() {{}}
function leaveBattlePreview() {{}}
async function loadCards() {{}}
let metadataRefreshes = 0;
async function loadProjectIds() {{ metadataRefreshes++; }}
let resolveFetch;
const requests = [];
function fetch(url, options) {{
  requests.push({{url, options}});
  return new Promise(resolve => {{ resolveFetch = resolve; }});
}}
function scheduleCardPreview() {{}}
function cPreviewProject() {{}}
const EVOLVE_TYPES = new Set(['战斗']);
const NONNEG_TYPES = new Set();
const STATS_BY_TYPE = {{战斗: []}};
const STAT_MATRIX = {{战斗: {{}}}};
{ensure_art}
{build}
{save}
function findFileInput(node) {{
  if (node.type === 'file') return node;
  for (const child of node.children) {{ const found = findFileInput(child); if (found) return found; }}
  return null;
}}
(async () => {{
  buildForm();
  const input = findFileInput(div);
  input.files = [{{name: 'a.png', size: 1, type: 'image/png'}}];
  const pending = input.onchange();
  while (!resolveFetch) await Promise.resolve();
  if (changeId) formData.id = '02';
  formData.description = '上传期间仅编辑其他字段';
  formData.token = false;
  formData.shikigami = '在途所属';
  contentRev++;
  cDirty = true;
  resolveFetch({{ok: true, json: async () => ({{path: '10510101.png', id: '10510101'}})}});
  await pending;
  assert.strictEqual(metadataRefreshes, 1);
  const expectedId = changeId ? '02' : '10510101';
  assert.strictEqual(formData.id, expectedId);
  assert.strictEqual(formData.description, '上传期间仅编辑其他字段');
  assert.strictEqual(formData.token, false);
  assert.strictEqual(formData.shikigami, '在途所属');
  assert.strictEqual(cDirty, true);
  assert.deepStrictEqual(formData.artwork.images[0],
    {{offset_x: 7, path: '10510101.png'}});
  assert.deepStrictEqual(cardData, {{id: '10510101', token: true, shikigami: '甲',
    artwork: {{images: [{{offset_x: 3, path: '10510101.png'}}]}}}});
  assert.ok(requests[0].url.includes(changeId ? 'id=01' : 'id='));

  fetch = async (url, options) => {{
    requests.push({{url, options}});
    return {{ok: true, json: async () => ({{stem: 'A', updated: [], id: '10510101'}})}};
  }};
  assert.strictEqual(await saveCard(), true);
  const nextSave = JSON.parse(requests[1].options.body);
  assert.strictEqual(nextSave.id, expectedId);
  assert.strictEqual(nextSave.token, false);
  assert.strictEqual(nextSave.shikigami, '在途所属');
  assert.strictEqual(nextSave.artwork.images[0].path, '10510101.png');
  assert.strictEqual(metadataRefreshes, 2);
  console.log('OK');
}})().catch(e => {{ console.error(e); process.exit(1); }});
"""
    _run_node(tmp_path, driver)






























@pytest.mark.skipif(NODE is None, reason="node 不可用")
def test_save_stops_when_selection_changes_during_project_id_refresh(tmp_path):
    save = _extract_js(_script(), "async function saveCard()")
    driver = f"""
const assert = require('node:assert');
let selectSeq = 0, contentRev = 0, curProject = 'P', curCard = 'A';
let formData = {{name: 'A'}}, cardData = null, cDirty = true;
const cStatusEl = {{textContent: ''}};
let resolveSave, resolveRefresh, reloads = 0, undoResets = 0;
function askBusy() {{ return false; }}
function storageBusy() {{ return false; }}
function guiDebug() {{}}
function validateCardJS() {{ return []; }}
function ensureBattleState() {{}}
function scheduleBattlePreview() {{}}
function battleRenderCard() {{ return formData; }}
async function confirmFallbackNaming() {{ return true; }}
function deepCopy(value) {{ return JSON.parse(JSON.stringify(value)); }}
function enc(value) {{ return value; }}
function fetch() {{ return new Promise(resolve => {{ resolveSave = resolve; }}); }}
function loadProjectIds() {{ return new Promise(resolve => {{ resolveRefresh = resolve; }}); }}
function showFormErrors() {{}}
function resetUndo() {{ undoResets++; }}
async function loadCards() {{ reloads++; }}
const document = {{getElementById: () => null}};
{save}
(async () => {{
  const pending = saveCard();
  while (!resolveSave) await Promise.resolve();
  resolveSave({{ok: true, json: async () => ({{stem: 'A', updated: [], id: '10510101'}})}});
  while (!resolveRefresh) await Promise.resolve();
  selectSeq++; curCard = null; cDirty = true;
  resolveRefresh();
  assert.strictEqual(await pending, true);
  assert.strictEqual(reloads, 0);
  assert.strictEqual(undoResets, 0);
  assert.strictEqual(cDirty, true);
  console.log('OK');
}})().catch(e => {{ console.error(e); process.exit(1); }});
"""
    _run_node(tmp_path, driver)






@pytest.mark.skipif(NODE is None, reason="node 不可用")
def test_tutorial_write_barrier_blocks_network_without_breaking_preview(tmp_path):
    functions = "\n".join(_extract_js(_script(), decl) for decl in (
        "function tracksStorageWrite(args)",
        "window.fetch = (...args) =>",
    ))
    driver = f"""
const assert = require('node:assert');
let tutorialMode = true, pendingStorageWrites = 0;
let serverDownShown = false, manualShutdown = false;
const calls = [];
const window = {{fetch: (...args) => {{ calls.push(args); return Promise.resolve({{ok: true}}); }}}};
const _origFetch = window.fetch.bind(window);
{functions}
(async () => {{
  const blocked = await window.fetch('/api/projects/P/cards/A', {{method: 'PUT'}});
  assert.strictEqual(blocked.status, 409);
  assert.strictEqual(calls.length, 0);
  assert.strictEqual(pendingStorageWrites, 0);
  await window.fetch('/api/preview', {{method: 'POST'}});
  assert.strictEqual(calls.length, 1);
  assert.strictEqual(pendingStorageWrites, 0);
  console.log('OK');
}})().catch(e => {{ console.error(e); process.exit(1); }});
"""
    _run_node(tmp_path, driver)














@pytest.mark.skipif(NODE is None, reason="node 不可用")
def test_backup_import_refreshes_loaded_layout(tmp_path):
    source = (EDITOR_HTML.parent / "editor-backup.js").read_text(encoding="utf-8")
    refresh = _extract_js(source, "async function refreshLayoutsAfterBackupImport()")
    driver = f"""
const assert = require('node:assert');
let layouts = {{机制: {{font_size: 12}}}}, dirty = true, singleDirty = true, layoutInited = true;
let cardLayoutMode = 'old', curType = '式神';
const calls = [];
function exitCardLayout() {{ cardLayoutMode = null; singleDirty = false; calls.push(['exit']); }}
function captureLayoutSnapshot() {{ calls.push(['snapshot', layouts.机制.font_size]); }}
function buildTypes() {{ calls.push(['build']); }}
function selectType(type) {{ calls.push(['select', type]); }}
const fetch = async () => ({{ok: true, json: async () => ({{机制: {{font_size: 20}}}})}});
{refresh}
(async () => {{
  await refreshLayoutsAfterBackupImport();
  assert.strictEqual(layouts.机制.font_size, 20);
  assert.strictEqual(dirty, false);
  assert.deepStrictEqual(calls, [['exit'], ['snapshot', 20], ['build'], ['select', '式神']]);
  console.log('OK');
}})().catch(error => {{ console.error(error); process.exit(1); }});
"""
    _run_node(tmp_path, driver)


@pytest.mark.skipif(NODE is None, reason="node 不可用")
def test_confirm_discard_covers_layout_dirty(tmp_path):
    cards = (EDITOR_HTML.parent / "editor-cards.js").read_text(encoding="utf-8")
    confirm = _extract_js(cards, "async function confirmBackupDiscard(includeGlobalLayout)")
    driver = f"""
const assert = require('node:assert');
let tutorialMode = false, cDirty = false, mDirty = false, pDirty = false;
let dirty = true, singleDirty = false;
const prompts = [];
function askBusy() {{ return false; }}
function storageBusy() {{ return false; }}
async function confirmDiscard() {{ return true; }}
async function sessionConfirm(message) {{ prompts.push(message); return true; }}
{confirm}
(async () => {{
  assert.strictEqual(await confirmBackupDiscard(true), true);
  assert(prompts.some(text => text.includes('布局')));
  dirty = false; singleDirty = true;
  assert.strictEqual(await confirmBackupDiscard(false), true);
  assert.strictEqual(prompts.length, 2, '单卡布局切换前始终确认');
  console.log('OK');
}})().catch(error => {{ console.error(error); process.exit(1); }});
"""
    _run_node(tmp_path, driver)
