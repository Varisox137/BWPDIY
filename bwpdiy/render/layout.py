"""布局配置加载：用户布局优先，缺省回退包内 default_layout.json。

开发版与正式版用户文件均为 $HOME/.bwpdiy/layout.json。
布局 schema 见 docs/terminology.md「布局配置」。
"""

import copy
import json
from pathlib import Path

from bwpdiy.resources import layout_config_path

_DEFAULT = Path(__file__).with_name("default_layout.json")
FRAME_LAYOUT_TYPES = ("式神", "战斗", "法术", "形态", "幻境", "协战")
FRAME_LAYOUT_VARIANTS = ("blue", "black", "red")


def _fill_entity_defaults(entity: dict, default: dict) -> None:
    for key, value in default.items():
        if key == "frame_variants":
            continue  # 用户配置的框品始终相对其常规框，不混入包内另一套框品覆盖
        if key not in entity:
            entity[key] = copy.deepcopy(value)
        elif isinstance(value, dict) and isinstance(entity[key], dict):
            _fill_entity_defaults(entity[key], value)


def _base_layout(type_layout: dict) -> dict:
    return {key: value for key, value in type_layout.items() if key != "frame_variants"}


def _fill_element_defaults(layouts: dict, default: dict) -> None:
    for card_type in FRAME_LAYOUT_TYPES:
        type_layout = layouts.get(card_type)
        default_layout = default.get(card_type)
        if not isinstance(type_layout, dict) or not isinstance(default_layout, dict):
            continue
        elements = type_layout.get("elements")
        for name in ("burst", "status"):
            if name == "burst" and card_type in ("式神", "协战"):
                continue
            default_element = default_layout.get("elements", {}).get(name)
            if isinstance(elements, dict) and name not in elements and default_element:
                elements[name] = copy.deepcopy(default_element)
        default_burst = default_layout.get("elements", {}).get("burst")
        if default_burst and "pos" in default_burst:
            candidates = [type_layout, *(type_layout.get("frame_variants", {}) or {}).values()]
            for candidate in candidates:
                burst = candidate.get("elements", {}).get("burst")
                if not isinstance(burst, dict) or "pos" in burst or "offset" not in burst:
                    continue
                offset = burst.pop("offset")
                burst["pos"] = [default_burst["pos"][0] + offset[0],
                                default_burst["pos"][1] + offset[1] - 64]


def _materialize_frame_variants(layouts: dict) -> None:
    """把非常规框的稀疏覆盖补成编辑器使用的完整工作布局。"""
    for card_type in FRAME_LAYOUT_TYPES:
        type_layout = layouts.get(card_type)
        if not isinstance(type_layout, dict):
            continue
        configured = type_layout.get("frame_variants")
        if not isinstance(configured, dict):
            configured = {}
        base = _base_layout(type_layout)
        type_layout["frame_variants"] = {
            variant: merge_card_layout(base, configured.get(variant))
            for variant in FRAME_LAYOUT_VARIANTS
        }


def _layout_diff(current, default):
    if isinstance(current, dict) and isinstance(default, dict):
        result = {}
        for key, value in current.items():
            difference = _layout_diff(value, default.get(key))
            if difference is not None:
                result[key] = difference
        return result or None
    return None if current == default else copy.deepcopy(current)


def sparse_layouts(layouts: dict) -> dict:
    """按包内默认精简固定值；框品只保存相对当前常规框的额外差异。"""
    default = json.loads(_DEFAULT.read_text(encoding="utf-8"))
    result = {}
    for name, current in layouts.items():
        if name in FRAME_LAYOUT_TYPES:
            base = _base_layout(current)
            default_base = _base_layout(default[name])
            difference = _layout_diff(base, default_base) or {}
            configured = current.get("frame_variants") or {}
            default_variants = default[name].get("frame_variants") or {}
            variants = {}
            for variant in FRAME_LAYOUT_VARIANTS:
                if variant not in configured:
                    continue
                reference = base
                if not difference and variant in default_variants:
                    reference = merge_card_layout(default_base, default_variants[variant])
                sparse = _layout_diff(configured[variant], reference)
                if sparse:
                    variants[variant] = sparse
            if variants:
                difference["frame_variants"] = variants
        else:
            difference = _layout_diff(current, default.get(name))
        if difference:
            result[name] = difference
    return result


def normalize_layouts(layouts: dict) -> dict:
    """把稀疏布局恢复为完整有效布局；框品语义与本地/在线保存一致。"""
    layouts = copy.deepcopy(layouts)
    default = json.loads(_DEFAULT.read_text(encoding="utf-8"))
    _fill_element_defaults(layouts, default)
    for name, default_layout in default.items():
        if name not in layouts:
            layouts[name] = copy.deepcopy(default_layout)
            continue
        configured = layouts[name]
        if isinstance(configured, dict) and isinstance(default_layout, dict):
            _fill_entity_defaults(configured, default_layout)
    layouts = {**{name: layouts[name] for name in default},
               **{name: value for name, value in layouts.items() if name not in default}}
    _materialize_frame_variants(layouts)
    return layouts


def load_layouts(assets_dir: Path) -> dict:
    """加载用户布局并递归补齐包内默认；框品在常规框基础上再合并。"""
    path = layout_config_path(Path(assets_dir))
    if not path.is_file():
        path = _DEFAULT
    return normalize_layouts(json.loads(path.read_text(encoding="utf-8")))


def get_type_layout(layouts: dict, card_type: str,
                    frame_variant: str = "norm") -> dict:
    """取类型与框品的有效布局；非常规框合并稀疏覆盖，不携带其他框配置。"""
    if card_type not in layouts:
        raise ValueError(f"布局缺失: {card_type}")
    type_layout = layouts[card_type]
    base = _base_layout(type_layout)
    if frame_variant == "norm":
        return base
    variants = type_layout.get("frame_variants")
    if not isinstance(variants, dict):
        return base
    return merge_card_layout(base, variants.get(frame_variant))


def merge_card_layout(base: dict, override: dict | None) -> dict:
    """稀疏布局覆盖合并：深拷贝 base，按 section→名称→键两级合并 override。
    用于框品全局覆盖与卡牌 yaml 的单卡 layout 段；base 不被修改，畸形数据安全跳过。
    """
    merged = copy.deepcopy(base)
    if not isinstance(override, dict):
        return merged
    for section in ("elements", "text_regions"):
        items = override.get(section)
        if not isinstance(items, dict):
            continue
        target = merged.setdefault(section, {})
        for name, item in items.items():
            if isinstance(item, dict):
                target.setdefault(name, {}).update(item)
    return merged
