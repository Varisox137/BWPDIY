"""作品与卡库备份转换。桌面原生数据保留在 store 层，JSON 不进入卡牌 schema。"""

from __future__ import annotations

import base64
import copy
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

from PIL import Image

from .projects import (
    StoreError,
    list_cards,
    list_mechanisms,
    list_projects,
    load_card,
    load_mechanism,
    load_project,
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
    source = (images_dir / name).resolve()
    try:
        source.relative_to(images_dir.resolve())
    except ValueError:
        return None
    if source.is_symlink() or not source.is_file():
        return None
    return name, source


def _read_image(source: Path) -> bytes:
    try:
        if source.stat().st_size > _MAX_IMAGE_BYTES:
            raise StoreError(f"卡图超过 64 MiB：{source.name}", code="invalid_data")
        raw = source.read_bytes()
        with Image.open(BytesIO(raw)) as img:
            if img.width * img.height > _MAX_IMAGE_PIXELS:
                raise StoreError(f"卡图超过像素上限：{source.name}", code="invalid_data")
            img.load()
        return raw
    except StoreError:
        raise
    except (OSError, ValueError) as exc:
        raise StoreError(f"卡图无法读取：{source.name}", code="invalid_data") from exc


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


def _ui_card(data: dict) -> tuple[dict, dict, dict]:
    card = {key: copy.deepcopy(value) for key, value in data.items()
            if key not in {"artwork", "portrait", "text_layout"}}
    card["auto_layout"] = data.get("text_layout") != "off"
    ref = _image_refs(data, first_only=True)[0]
    artwork = {key: copy.deepcopy(value) for key, value in ref.items() if key != "path"}
    portrait = copy.deepcopy(data.get("portrait")) if isinstance(data.get("portrait"), dict) else {}
    return card, artwork, portrait


def export_card_work(library: Path, project: str, data: dict) -> tuple[dict, int]:
    """当前卡牌转在线 schema 1；只包含首图，不改写本地数据。"""
    card, artwork, portrait = _ui_card(data)
    images: list[dict] = []
    missing = _pack_image(Path(library) / project / "images", data,
                          _image_refs(data, first_only=True)[0], project, {}, images)
    packed = None
    if images:
        record = images[0]
        suffix = Path(record["path"]).suffix.lower()
        packed = {"name": record["name"], "path": f"artwork{suffix}", "bytes": record["bytes"]}
    return {
        "schema": 1, "saved_at": _saved_at(), "project": project,
        "state": {"tab": "card", "card": card, "artwork": artwork, "portrait": portrait,
                  "entity": {}, "mechanism": {}, "width": ""},
        "artwork": packed, "layouts": None,
    }, int(missing)


def export_mechanism_work(project: str, data: dict) -> dict:
    return {
        "schema": 1, "saved_at": _saved_at(), "project": project,
        "state": {"tab": "mechanism", "card": {}, "artwork": {}, "portrait": {},
                  "entity": {}, "mechanism": copy.deepcopy(data), "width": ""},
        "artwork": None, "layouts": None,
    }


def export_library_backup(library: Path, layouts: dict) -> tuple[dict, int]:
    """导出完整原生库；任何损坏 YAML 都明确失败，避免静默生成缺卡备份。"""
    projects = []
    images: list[dict] = []
    cache: dict = {}
    missing = 0
    for project in list_projects(library):
        meta = load_project(library, project)
        groups = list_cards(library, project)
        cards = []
        for group in groups["shikigami"] + groups["cards"]:
            for version in group["versions"]:
                data = load_card(library, project, version["stem"])
                cards.append(data)
                for ref in _image_refs(data):
                    missing += int(_pack_image(Path(library) / project / "images", data, ref,
                                               project, cache, images))
        projects.append({"name": project, "id": meta["id"],
                         "release_date": meta["release_date"], "cards": cards})
    mechanisms = [load_mechanism(library, version["stem"])
                  for group in list_mechanisms(library) for version in group["versions"]]
    return {
        "format": "bwpdiy-library", "schema": 3, "saved_at": _saved_at(),
        "projects": projects, "mechanisms": mechanisms, "images": images,
        "layouts": {"schema": 1, "layouts": copy.deepcopy(layouts)},
    }, missing
