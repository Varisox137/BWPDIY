"""作品与卡库备份转换。桌面原生数据保留在 store 层，JSON 不进入卡牌 schema。"""

from __future__ import annotations

import base64
import binascii
import copy
import json
import re
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

from PIL import Image

from .projects import (
    MECH_DIR_NAME,
    StoreError,
    _all_card_data,
    _check_name,
    _split_stem,
    atomic_write_bytes,
    create_project,
    delete_mechanism,
    delete_project,
    list_cards,
    list_mechanisms,
    list_projects,
    load_card,
    load_mechanism,
    load_project,
    save_card,
    save_mechanism,
)
from .schema import (
    _allowed_fields,
    _validate_version_date,
    layout_numbers_valid,
    prune_card_defaults,
    prune_mechanism_defaults,
    validate_card,
    validate_mechanism,
)

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
_MAX_IMAGE_BYTES = 64 * 1024 * 1024
_MAX_IMAGE_PIXELS = 64_000_000


def _saved_at() -> str:
    return datetime.now(timezone.utc).isoformat()


def _image_refs(data: dict, first_only: bool = False) -> list[dict]:
    artwork = data.get("artwork")
    images = artwork.get("images") if isinstance(artwork, dict) else None
    refs = [dict(item) for item in images if isinstance(item, dict)] if isinstance(images, list) else []
    if not refs:
        refs = [{}]
    return refs[:1] if first_only else refs


def _image_source(images_dir: Path, data: dict, ref: dict) -> tuple[str, Path] | None:
    raw = ref.get("path")
    name = raw if isinstance(raw, str) and raw else f"{data.get('id') or data.get('name', '')}.png"
    path = Path(name)
    if (path.is_absolute() or path.name != name or not name or path.suffix.lower() not in _IMAGE_EXTS
            or images_dir.is_symlink()):
        return None
    candidate = images_dir / name
    if candidate.is_symlink():
        return None
    source = candidate.resolve()
    try:
        source.relative_to(images_dir.resolve())
    except ValueError:
        return None
    if not source.is_file():
        return None
    return name, source


def _validate_image_bytes(raw: bytes, name: str) -> None:
    if not raw or len(raw) > _MAX_IMAGE_BYTES:
        raise StoreError(f"卡图为空或超过 64 MiB：{name}", code="invalid_data")
    try:
        with Image.open(BytesIO(raw)) as img:
            if img.width * img.height > _MAX_IMAGE_PIXELS:
                raise StoreError(f"卡图超过像素上限：{name}", code="invalid_data")
            img.load()
    except StoreError:
        raise
    except Exception as exc:
        raise StoreError(f"不是有效的图片文件：{name}", code="invalid_data") from exc


def _read_image(source: Path) -> bytes:
    try:
        if source.stat().st_size > _MAX_IMAGE_BYTES:
            raise StoreError(f"卡图超过 64 MiB：{source.name}", code="invalid_data")
        raw = source.read_bytes()
    except OSError as exc:
        raise StoreError(f"卡图无法读取：{source.name}", code="invalid_data") from exc
    _validate_image_bytes(raw, source.name)
    return raw


def _pack_image(images_dir: Path, data: dict, ref: dict, project: str,
                cache: dict, output: list) -> bool:
    """打包一个引用；返回是否缺失。项目外、不存在或非法路径按缺图处理。"""
    found = _image_source(images_dir, data, ref)
    if found is None:
        return True
    name, source = found
    key = (project, name)
    if key not in cache:
        record = {"project": project, "path": name, "name": source.name,
                  "bytes": base64.b64encode(_read_image(source)).decode("ascii")}
        cache[key] = record
        output.append(record)
    return False


def _ui_card(data: dict) -> tuple[dict, dict, dict, dict]:
    card = {key: copy.deepcopy(value) for key, value in data.items()
            if key not in {"artwork", "portrait", "entity_art", "text_layout"}}
    card["auto_layout"] = data.get("text_layout") != "off"
    ref = _image_refs(data, first_only=True)[0]
    artwork = {key: copy.deepcopy(value) for key, value in ref.items() if key != "path"}
    portrait = copy.deepcopy(data.get("portrait")) if isinstance(data.get("portrait"), dict) else {}
    entity_art = copy.deepcopy(data.get("entity_art")) if isinstance(data.get("entity_art"), dict) else {}
    return card, artwork, portrait, entity_art


def _project_images_dir(library: Path, project: str) -> Path:
    library = Path(library)
    project_dir = library / project
    if project_dir.is_symlink() or project_dir.resolve().parent != library.resolve():
        raise StoreError(f"项目目录越出卡牌库或为符号链接：{project}", code="path_escape")
    return project_dir / "images"


def export_card_work(library: Path, project: str, data: dict) -> tuple[dict, int]:
    """当前卡牌转在线 schema 1；只包含首图，不改写本地数据。"""
    data = prune_card_defaults(data)
    card, artwork, portrait, entity_art = _ui_card(data)
    images: list[dict] = []
    missing = _pack_image(_project_images_dir(library, project), data,
                          _image_refs(data, first_only=True)[0], project, {}, images)
    packed = None
    if images:
        record = images[0]
        suffix = Path(record["path"]).suffix.lower()
        packed = {"name": record["name"], "path": f"artwork{suffix}", "bytes": record["bytes"]}
    return {
        "schema": 1, "saved_at": _saved_at(), "project": project,
        "state": {"tab": "card", "card": card, "artwork": artwork, "portrait": portrait,
                  "entity_art": entity_art, "entity": {}, "mechanism": {}, "width": ""},
        "artwork": packed, "layouts": None,
    }, int(missing)


def export_mechanism_work(project: str, data: dict) -> dict:
    data = prune_mechanism_defaults(data)
    return {
        "schema": 1, "saved_at": _saved_at(), "project": project,
        "state": {"tab": "mechanism", "card": {}, "artwork": {}, "portrait": {}, "entity_art": {},
                  "entity": {}, "mechanism": copy.deepcopy(data), "width": ""},
        "artwork": None, "layouts": None,
    }


def export_library_backup(library: Path, layouts: dict) -> tuple[dict, int]:
    """导出完整原生库；任何损坏 YAML 都明确失败，避免静默生成缺卡备份。"""
    if not isinstance(layouts, dict) or not layouts or not layout_numbers_valid(layouts):
        raise StoreError("布局为空或含非法数值，拒绝导出", code="invalid_data")
    projects = []
    images: list[dict] = []
    cache: dict = {}
    missing = 0
    for project in list_projects(library):
        images_dir = _project_images_dir(library, project)
        meta = load_project(library, project)
        groups = list_cards(library, project)
        cards = []
        for group in groups["shikigami"] + groups["cards"]:
            for version in group["versions"]:
                data = prune_card_defaults(load_card(library, project, version["stem"]))
                cards.append(data)
                for ref in _image_refs(data):
                    missing += int(_pack_image(images_dir, data, ref, project, cache, images))
        projects.append({"name": project, "id": meta["id"],
                         "release_date": meta["release_date"], "cards": cards})
    mechanisms = [prune_mechanism_defaults(load_mechanism(library, version["stem"]))
                  for group in list_mechanisms(library) for version in group["versions"]]
    return {
        "format": "bwpdiy-library", "schema": 3, "saved_at": _saved_at(),
        "projects": projects, "mechanisms": mechanisms, "images": images,
        "layouts": {"schema": 1, "layouts": copy.deepcopy(layouts)},
    }, missing


# ---------- 导入：先完整解码，再只新增项目/机制 ----------
_MAX_PROJECTS = 1000
_MAX_CARDS = 100_000
_MAX_MECHANISMS = 10_000
_MAX_WORKS = 1000


def _invalid(message: str) -> None:
    raise StoreError(message, code="invalid_data")


def _object(value, label: str) -> dict:
    if not isinstance(value, dict):
        _invalid(f"{label}必须是对象")
    return value


def _array(value, label: str, limit: int) -> list:
    if not isinstance(value, list) or len(value) > limit:
        _invalid(f"{label}必须是数组且最多 {limit} 项")
    return value


def _project_name(value) -> str:
    if not isinstance(value, str) or not value.strip():
        _invalid("备份项目名不能为空")
    if value.casefold() == MECH_DIR_NAME:
        _invalid("备份项目名不能使用机制保留名")
    _check_name(value, "项目名")
    return value


def _decode_layouts(value) -> dict | None:
    if value is None:
        return None
    wrapper = _object(value, "布局记录")
    if wrapper.get("schema") != 1 or not isinstance(wrapper.get("layouts"), dict):
        _invalid("布局记录格式无效")
    layouts = copy.deepcopy(wrapper["layouts"])
    if not layouts or not layout_numbers_valid(layouts):
        _invalid("布局为空或含非法数值")
    return layouts


def _decode_image(record, project: str, path: str) -> bytes:
    _object(record, "图片记录")
    encoded = record.get("bytes")
    if not isinstance(encoded, str) or len(encoded) > ((_MAX_IMAGE_BYTES + 2) // 3) * 4 + 4:
        _invalid(f"图片编码大小异常：{path}")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise StoreError(f"图片 base64 编码无效：{path}", code="invalid_data") from exc
    _validate_image_bytes(raw, path)
    return raw


def _safe_image_name(value) -> str:
    if not isinstance(value, str) or not value:
        _invalid("图片路径不能为空")
    path = Path(value)
    if path.is_absolute() or path.name != value or path.suffix.lower() not in _IMAGE_EXTS:
        _invalid(f"图片路径非法：{value}")
    return value


def _check_card_image_paths(data: dict) -> None:
    artwork = data.get("artwork")
    images = artwork.get("images") if isinstance(artwork, dict) else None
    if images is None:
        return
    if not isinstance(images, list):
        _invalid("artwork.images 必须是数组")
    for ref in images:
        if not isinstance(ref, dict):
            _invalid("卡图引用必须是对象")
        if ref.get("path"):
            _safe_image_name(ref["path"])


_WORK_UI_SPILL_FIELDS = frozenset({
    "power", "health", "power+", "shield+", "health+", "durability",
    "faction", "faction_style", "level", "rarity", "shikigami", "shikigami1",
    "shikigami2", "special_type", "evolve", "token", "duo_frame", "entity_shikigami",
})


def _normalize_work_card(data: dict) -> None:
    """在线作品状态会携带其他卡型控件字段；仅移除这些已知跨类型字段。"""
    allowed = _allowed_fields(data.get("type"))
    for field in _WORK_UI_SPILL_FIELDS:
        if field not in allowed:
            data.pop(field, None)
    date = data.get("version_date")
    if isinstance(date, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        data["version_date"] = date.replace("-", "")


def _int_fields(data: dict, fields: tuple[str, ...]) -> None:
    for field in fields:
        if field not in data:
            continue
        value = data[field]
        if isinstance(value, bool):
            _invalid(f"字段 {field} 数值无效")
        if value == "" or value is None:
            data.pop(field, None)
            continue
        try:
            data[field] = int(value)
        except (TypeError, ValueError) as exc:
            raise StoreError(f"字段 {field} 必须是整数", code="invalid_data") from exc


def _number_fields(data: dict) -> None:
    for field in ("offset_x", "offset_y", "scale", "rotate"):
        if field not in data:
            continue
        try:
            value = float(data[field])
        except (TypeError, ValueError) as exc:
            raise StoreError(f"卡图字段 {field} 必须是数字", code="invalid_data") from exc
        if value != value or abs(value) == float("inf"):
            _invalid(f"卡图字段 {field} 必须是有限数字")
        data[field] = int(value) if value.is_integer() else value


def _native_from_work(work, index: int, projects: dict, images: dict) -> None:
    work = _object(work, "作品记录")
    if work.get("schema") != 1:
        _invalid("作品记录 schema 必须为 1")
    state = _object(work.get("state"), "作品状态")
    project = _project_name(str(work.get("project") or "默认项目"))
    entry = projects.setdefault(project, {"name": project, "id": "", "release_date": "", "cards": []})
    tab = state.get("tab")
    if tab == "card":
        data = copy.deepcopy(_object(state.get("card") or {}, "卡牌状态"))
        data.pop("artwork", None)
        data.pop("portrait", None)
        data.pop("entity_art", None)
        auto_layout = data.pop("auto_layout", True)
        if auto_layout is False:
            data["text_layout"] = "off"
        else:
            data.pop("text_layout", None)
        if not isinstance(data.get("name"), str) or not data["name"].strip():
            data["name"] = "未命名卡牌"
        _normalize_work_card(data)
        _int_fields(data, ("level", "power", "health", "power+", "shield+", "health+",
                           "durability", "faction_style", "inline_faction_style", "text_font_size"))
        if data.get("level") == 0:
            data.pop("level")
        artwork = copy.deepcopy(_object(state.get("artwork") or {}, "卡图状态"))
        _number_fields(artwork)
        portrait = copy.deepcopy(_object(state.get("portrait") or {}, "头像状态"))
        _number_fields(portrait)
        entity_art = copy.deepcopy(_object(state.get("entity_art") or {}, "小卡卡图状态"))
        _number_fields(entity_art)
        packed = work.get("artwork")
        if packed is not None:
            _object(packed, "作品卡图")
            original_path = _safe_image_name(packed.get("path"))
            suffix = Path(original_path).suffix.lower()
            path = f"work-{index}{suffix}"
            artwork["path"] = path
            images[(project, path)] = _decode_image(packed, project, path)
        elif artwork:
            artwork["path"] = f"work-{index}.png"
        if artwork:
            data["artwork"] = {"images": [artwork]}
        if portrait and "portrait" in _allowed_fields(data.get("type")):
            data["portrait"] = portrait
        if entity_art and "entity_art" in _allowed_fields(data.get("type")):
            data["entity_art"] = entity_art
        _check_card_image_paths(data)
        errors = validate_card(data)
        if errors:
            _invalid("；".join(errors))
        entry["cards"].append(data)
    elif tab == "mechanism":
        data = copy.deepcopy(_object(state.get("mechanism") or {}, "机制状态"))
        if not isinstance(data.get("name"), str) or not data["name"].strip():
            data["name"] = "未命名机制"
        if data.get("badge") in ("", None):
            data.pop("badge", None)
        _int_fields(data, ("chars_per_line", "inline_faction_style"))
        data.setdefault("global", False)
        if data["global"] is False:
            data["project"] = project
        errors = validate_mechanism(data)
        if errors:
            _invalid("；".join(errors))
        entry.setdefault("mechanisms", []).append(data)
    else:
        _invalid("作品类型无效")


def _decode_works(source: dict) -> dict:
    if source.get("schema") == 1:
        works = [source]
        layouts = None
    else:
        works = _array(source.get("works"), "作品列表", _MAX_WORKS)
        if not works:
            _invalid("备份没有作品")
        layouts = _decode_layouts(source.get("layouts"))
    projects: dict = {}
    images: dict = {}
    for index, work in enumerate(works, 1):
        _native_from_work(work, index, projects, images)
    mechanisms = []
    for entry in projects.values():
        mechanisms.extend(entry.pop("mechanisms", []))
    return {"projects": list(projects.values()), "mechanisms": mechanisms,
            "images": images, "layouts": layouts}


def _decode_native(source: dict) -> dict:
    if source.get("format") != "bwpdiy-library":
        _invalid("不是 BWPDIY 完整卡库备份")
    raw_projects = _array(source.get("projects"), "项目列表", _MAX_PROJECTS)
    raw_mechanisms = _array(source.get("mechanisms"), "机制列表", _MAX_MECHANISMS)
    raw_images = _array(source.get("images"), "图片列表", _MAX_CARDS)
    projects = []
    project_names = set()
    card_count = 0
    for raw in raw_projects:
        raw = _object(raw, "项目记录")
        name = _project_name(raw.get("name"))
        if name in project_names:
            _invalid(f"备份项目重复：{name}")
        project_names.add(name)
        project_id = raw.get("id", "")
        if not isinstance(project_id, str) or (project_id and
                (len(project_id) != 3 or not project_id.isdigit())):
            _invalid(f"项目 ID 无效：{name}")
        release_date = raw.get("release_date", "")
        if _validate_version_date(release_date):
            _invalid(f"项目发布日期无效：{name}")
        cards = _array(raw.get("cards"), f"项目卡牌：{name}", _MAX_CARDS)
        card_count += len(cards)
        if card_count > _MAX_CARDS:
            _invalid("卡牌总数超过上限")
        checked_cards = []
        for data in cards:
            data = copy.deepcopy(_object(data, "卡牌记录"))
            errors = validate_card(data)
            if errors:
                _invalid("；".join(errors))
            _check_card_image_paths(data)
            checked_cards.append(data)
        projects.append({"name": name, "id": project_id,
                         "release_date": release_date, "cards": checked_cards})
    mechanisms = []
    for data in raw_mechanisms:
        data = copy.deepcopy(_object(data, "机制记录"))
        errors = validate_mechanism(data)
        if errors:
            _invalid("；".join(errors))
        if data.get("global") is False and data.get("project") not in project_names:
            _invalid(f"机制所属项目不在备份中：{data.get('project')}")
        mechanisms.append(data)
    images = {}
    for record in raw_images:
        record = _object(record, "图片记录")
        project = _project_name(record.get("project"))
        if project not in project_names:
            _invalid(f"图片所属项目不在备份中：{project}")
        path = _safe_image_name(record.get("path"))
        key = (project, path)
        if key in images:
            _invalid(f"图片记录重复：{project}/{path}")
        images[key] = _decode_image(record, project, path)
    return {"projects": projects, "mechanisms": mechanisms, "images": images,
            "layouts": _decode_layouts(source.get("layouts"))}


def _decode_backup(source) -> dict:
    source = _object(source, "备份")
    schema = source.get("schema")
    if schema in (1, 2):
        return _decode_works(source)
    if schema == 3:
        return _decode_native(source)
    _invalid(f"不支持的备份 schema：{schema}")


def _check_version_groups(projects: list[dict], mechanisms: list[dict]) -> None:
    for project in projects:
        groups = {}
        for data in project["cards"]:
            key = (data.get("id") or "", data.get("name"))
            groups.setdefault(key, []).append(data)
        main = sum(1 for (cid, name), versions in groups.items()
                   if versions[0]["type"] == "式神" and not versions[0].get("shikigami"))
        if main > 49 or len(groups) - main > 299:
            _invalid(f"项目卡牌组数超过桌面上限：{project['name']}")
        for versions in groups.values():
            dates = [data.get("version_date") or "" for data in versions]
            if len(versions) > 1 and (any(not value for value in dates) or len(set(dates)) != len(dates)):
                _invalid(f"同组版本日期为空或重复：{versions[0].get('name')}")
    mech_groups = {}
    for data in mechanisms:
        mech_groups.setdefault(data["name"], []).append(data)
    for versions in mech_groups.values():
        dates = [data.get("version_date") or "" for data in versions]
        if len(versions) > 1 and (any(not value for value in dates) or len(set(dates)) != len(dates)):
            _invalid(f"机制版本日期为空或重复：{versions[0]['name']}")


def _unique_name(base: str, used: set[str]) -> str:
    candidate = base
    suffix = 2
    folded = {name.casefold() for name in used}
    while candidate.casefold() in folded:
        candidate = f"{base} {suffix}"
        suffix += 1
    return candidate


def _restore_layout(path: Path, content: bytes | None) -> None:
    if content is None:
        path.unlink(missing_ok=True)
    else:
        atomic_write_bytes(path, content)


def import_library_backup(library: Path, source: dict, *, layout_path: Path | None = None,
                          apply_layout: bool = False) -> dict:
    """合并备份；只新增项目和机制，任一失败清理本次内容并恢复布局。"""
    decoded = _decode_backup(source)
    projects = decoded["projects"]
    mechanisms = decoded["mechanisms"]
    _check_version_groups(projects, mechanisms)
    layouts = decoded["layouts"]
    if apply_layout and layouts is not None and layout_path is None:
        _invalid("未提供布局保存路径")

    library = Path(library)
    existing_projects = set(list_projects(library))
    project_names = set(existing_projects)
    project_ids = {load_project(library, name)["id"] for name in existing_projects}
    used_card_ids = {data["id"] for data in _all_card_data(library)
                     if isinstance(data.get("id"), str) and data["id"]}
    used_mechanisms = {group["name"] for group in list_mechanisms(library) if group["name"]}
    mechanism_dir = library / MECH_DIR_NAME
    if mechanism_dir.is_dir():
        used_mechanisms.update(_split_stem(path.stem)[0] for path in mechanism_dir.glob("*.yaml"))
    created_projects: list[str] = []
    created_mechanisms: list[str] = []
    project_mapping: dict[str, str] = {}
    first_project = ""
    first_card = ""
    first_mechanism = ""
    renamed_projects = 0
    reassigned_ids = 0
    renamed_mechanisms = 0
    dropped_mech_shikigami = 0
    card_count = 0
    project_shikigami = {project["name"]: {card["name"] for card in project["cards"]
                                          if card["type"] == "式神" and not card.get("shikigami")}
                         for project in projects}
    old_layout = None
    layout_written = False
    if layout_path is not None and layout_path.is_file():
        old_layout = layout_path.read_bytes()

    try:
        for source_project in projects:
            original_name = source_project["name"]
            name = _unique_name(original_name, project_names)
            renamed_projects += int(name != original_name)
            project_names.add(name)
            project_mapping[original_name] = name
            project_id = source_project["id"]
            if project_id and project_id in project_ids:
                project_id = ""
            created_projects.append(name)  # 建项中途失败也由外层清理本次目录
            create_project(library, name, project_id, source_project["release_date"])
            if project_id:
                project_ids.add(project_id)
            first_project = first_project or name
            images_dir = library / name / "images"
            for (image_project, path), raw in decoded["images"].items():
                if image_project == original_name:
                    atomic_write_bytes(images_dir / path, raw)

            groups: dict[tuple[str, str], list[dict]] = {}
            shikigami_ids: dict[str, str] = {}
            for data in source_project["cards"]:
                groups.setdefault((data.get("id") or "", data["name"]), []).append(data)
            ordered = sorted(groups.items(), key=lambda item: not (
                item[1][0]["type"] == "式神" and not item[1][0].get("shikigami")))
            for (old_id, _name), versions in ordered:
                versions = sorted(versions, key=lambda data: data.get("version_date") or "", reverse=True)
                new_id = old_id
                latest = versions[0]
                owner_id = shikigami_ids.get(latest.get("shikigami"), "")
                if (len(new_id) == 2 and latest["type"] != "协战"
                        and len(owner_id) == 6 and owner_id.isdigit()):
                    new_id = owner_id + new_id
                if new_id and new_id in used_card_ids:
                    new_id = ""
                    reassigned_ids += 1
                for original in versions:
                    data = copy.deepcopy(original)
                    data["id"] = new_id
                    if new_id != old_id:
                        artwork = data.get("artwork")
                        refs = artwork.get("images") if isinstance(artwork, dict) else None
                        first = refs[0] if isinstance(refs, list) and refs and isinstance(refs[0], dict) else {}
                        if not first.get("path"):
                            fallback = f"{old_id or data['name']}.png"
                            if (original_name, fallback) in decoded["images"]:
                                first = dict(first)
                                first["path"] = fallback
                                data["artwork"] = dict(artwork) if isinstance(artwork, dict) else {}
                                data["artwork"]["images"] = [first, *(list(refs[1:]) if isinstance(refs, list) else [])]
                    base = new_id or data["name"]
                    stem = f"{base}@{data.get('version_date')}" if len(versions) > 1 else base
                    path, _ = save_card(library, name, stem, data)
                    saved = load_card(library, name, path.stem)
                    new_id = saved["id"]
                    used_card_ids.add(new_id)
                    if saved["type"] == "式神" and not saved.get("shikigami"):
                        shikigami_ids[saved["name"]] = new_id
                    first_card = first_card or path.stem
                    card_count += 1

        mech_groups: dict[str, list[dict]] = {}
        for data in mechanisms:
            mech_groups.setdefault(data["name"], []).append(data)
        for original_name, versions in mech_groups.items():
            name = _unique_name(original_name, used_mechanisms)
            renamed_mechanisms += int(name != original_name)
            used_mechanisms.add(name)
            versions = sorted(versions, key=lambda data: data.get("version_date") or "", reverse=True)
            for original in versions:
                data = copy.deepcopy(original)
                data["name"] = name
                if data.get("global") is False:
                    owner = data["project"]
                    if data.get("shikigami") and data["shikigami"] not in project_shikigami.get(owner, set()):
                        data.pop("shikigami", None)
                        dropped_mech_shikigami += 1
                    data["project"] = project_mapping.get(owner, owner)
                base = name if len(versions) == 1 else f"{name}@{data.get('version_date')}"
                path = save_mechanism(library, base, data)
                created_mechanisms.append(path.stem)
                first_mechanism = first_mechanism or path.stem

        if apply_layout and layouts is not None:
            data = json.dumps(layouts, ensure_ascii=False, indent=2).encode("utf-8")
            layout_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_bytes(layout_path, data)
            layout_written = True
    except BaseException:
        for stem in reversed(created_mechanisms):
            try:
                delete_mechanism(library, stem)
            except (OSError, StoreError):
                pass
        for name in reversed(created_projects):
            try:
                delete_project(library, name)
            except (OSError, StoreError):
                pass
        if layout_written:
            _restore_layout(layout_path, old_layout)
        raise

    return {
        "projects": len(created_projects), "cards": card_count, "mechanisms": len(created_mechanisms),
        "renamed_projects": renamed_projects, "reassigned_ids": reassigned_ids,
        "renamed_mechanisms": renamed_mechanisms,
        "dropped_mech_shikigami": dropped_mech_shikigami, "missing_layout": layouts is None,
        "selection": {"project": first_project, "stem": first_card, "mechanism": first_mechanism},
    }
