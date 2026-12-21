"""对局式神小卡的独立纯 PIL 渲染器。"""

import json
import math
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageOps

from bwpdiy.render.artwork import (
    ARTWORK_MAX_PIXELS, artwork_ref, fit_artwork, load_card_artwork)
from bwpdiy.render.assets import AssetLibrary, get_library
from bwpdiy.render.badges import (
    STAT_VALUE_COLORS, TYPE_FRAME_CODE, _paste_element, _render_digits,
    _render_infinity, _render_sign)
from bwpdiy.render.pipeline import _normalize_frame
from bwpdiy.render.size import (
    MAX_RENDER_PIXELS, MAX_RENDER_SIDE,
    fit_target_canvas, resolve_target_size, scale_layout)

ENTITY_SIZE = (96, 144)
ENTITY_MAX_COORD = 4096
ENTITY_MAX_ELEMENT_SIZE = 1024
ENTITY_MAX_FONT_SIZE = 256
ENTITY_MAX_STROKE_WIDTH = 32
ENTITY_MAX_STAT_DIGITS = 10
ENTITY_MAX_ART_WINDOW_SIDE = 8000
ENTITY_MAX_WORK_SIDE = 4096
ENTITY_MAX_WORK_PIXELS = 16_000_000
ENTITY_ART_Y_BIAS = -0.02
LEVEL_COLORS = {"yellow", "cyan", "purple", "red", "blue", "brown", "greyblue", "orange"}
ENTITY_FRAME_COLORS = {
    "norm": ((37, 39, 44, 238), (154, 158, 164, 255),
             (70, 73, 80, 255), (207, 210, 216, 220)),
    "blue": ((23, 30, 47, 238), (91, 119, 163, 255),
             (42, 54, 82, 255), (145, 165, 198, 220)),
    "black": ((18, 23, 31, 238), (198, 164, 93, 255),
              (55, 39, 25, 255), (235, 214, 153, 220)),
    "red": ((47, 24, 29, 238), (180, 101, 91, 255),
            (82, 40, 42, 255), (220, 151, 128, 220)),
}

_DEFAULT_LAYOUT = json.loads(Path(__file__).with_name("default_layout.json").read_text(
    encoding="utf-8"))["对局式神"]


def entity_eligible(card: dict) -> bool:
    return card.get("type") in {"式神", "形态"} or card.get("evolve") is True


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _finite_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def _bounded_number(value, maximum: int, positive: bool = False) -> bool:
    return (_finite_number(value) and abs(value) <= maximum
            and (not positive or value > 0))


def _bounded_pair(value) -> bool:
    return (isinstance(value, (list, tuple)) and len(value) == 2
            and all(_bounded_number(item, ENTITY_MAX_COORD) for item in value))


def validate_entity_art_window(window: dict) -> None:
    if not isinstance(window, dict):
        raise ValueError("卡图窗必须是对象")
    if not _bounded_pair(window.get("center")):
        raise ValueError("卡图窗 center 必须是两个有限且限幅的数值")
    width, height = window.get("width"), window.get("height")
    if not all(_finite_number(value) and value > 0 for value in (width, height)):
        raise ValueError("卡图窗宽高必须是有限正数")
    if width * height > ARTWORK_MAX_PIXELS:
        raise ValueError("卡图窗面积超像素上限")
    inner_width, inner_height = max(1, round(width)), max(1, round(height))
    if inner_width * inner_height > ARTWORK_MAX_PIXELS:
        raise ValueError("卡图窗面积超像素上限")
    if max(width, height) > ENTITY_MAX_ART_WINDOW_SIDE:
        raise ValueError("卡图窗宽高超尺寸上限")
    if not isinstance(window.get("frame_center"), bool):
        raise ValueError("卡图窗 frame_center 必须是布尔值")
    if not _bounded_number(window.get("offset_y"), ENTITY_MAX_COORD):
        raise ValueError("卡图窗 offset_y 必须是有限且限幅的数值")


@lru_cache(maxsize=16)
def _analyze_frame_art_window(width: int, height: int, alpha: bytes) -> tuple[float, float]:
    seen = bytearray(width * height)
    best = None
    for start, value in enumerate(alpha):
        if value >= 128 or seen[start]:
            continue
        stack = [start]
        seen[start] = 1
        area = 0
        left, top, right, bottom = width, height, -1, -1
        enclosed = True
        while stack:
            index = stack.pop()
            y, x = divmod(index, width)
            area += 1
            left, right = min(left, x), max(right, x)
            top, bottom = min(top, y), max(bottom, y)
            if x == 0 or y == 0 or x == width - 1 or y == height - 1:
                enclosed = False
            for neighbor in (index - 1, index + 1, index - width, index + width):
                if neighbor < 0 or neighbor >= width * height or seen[neighbor]:
                    continue
                ny, nx = divmod(neighbor, width)
                if abs(nx - x) + abs(ny - y) != 1 or alpha[neighbor] >= 128:
                    continue
                seen[neighbor] = 1
                stack.append(neighbor)
        if enclosed and (best is None or area > best[0]):
            best = (area, left, top, right, bottom)
    if best is None:
        raise ValueError("牌框缺少封闭卡图窗")
    _, left, top, right, bottom = best
    return ((left + right + 1) / 2, (top + bottom + 1) / 2)


def frame_art_window_center(frame: Image.Image) -> tuple[float, float]:
    alpha = frame.convert("RGBA").getchannel("A")
    return _analyze_frame_art_window(frame.width, frame.height, alpha.tobytes())


def validate_entity_state(state: dict) -> dict:
    if not isinstance(state, dict):
        raise ValueError("对局状态必须是映射")
    normalized = {
        "level": state.get("level", 1),
        "level_color": state.get("level_color", "yellow"),
        "frame_variant": state.get("frame_variant", "norm"),
        "power": state.get("power", 0),
        "health": state.get("health", 0),
        "combat_power": state.get("combat_power", 0),
        "shield": state.get("shield", 0),
        "energy": state.get("energy"),
        "countdown": state.get("countdown"),
        "defeated_countdown": state.get("defeated_countdown"),
        "art_scale": state.get("art_scale", 1.0),
        "art_offset_x": state.get("art_offset_x", 0),
        "art_offset_y": state.get("art_offset_y", 0),
        "art_rotate": state.get("art_rotate", 0),
    }
    for field in ("power", "health", "combat_power", "shield"):
        normalized[f"{field}_color"] = state.get(f"{field}_color")
    for field in ("power", "health", "combat_power", "shield", "level"):
        if not _is_int(normalized[field]):
            raise ValueError(f"{field} 必须是整数")
    if normalized["power"] < 0 or normalized["health"] < 0:
        raise ValueError("power/health 必须是非负整数")
    max_value = 10 ** ENTITY_MAX_STAT_DIGITS - 1
    for field in ("power", "health", "combat_power", "shield"):
        if abs(normalized[field]) > max_value:
            raise ValueError(f"{field} 数值位数不得超过 {ENTITY_MAX_STAT_DIGITS} 位")
        color = normalized[f"{field}_color"]
        if color is not None and (not isinstance(color, str) or color not in STAT_VALUE_COLORS):
            raise ValueError(f"{field}_color 非法")
    energy, countdown = normalized["energy"], normalized["countdown"]
    for field in ("energy", "countdown"):
        value = normalized[field]
        if value is not None and not _is_int(value):
            raise ValueError(f"{field} 必须是整数")
    if energy is not None and energy < 0:
        raise ValueError("energy 必须是非负整数")
    if countdown is not None and countdown < 0:
        raise ValueError("countdown 必须是非负整数")
    defeated = normalized["defeated_countdown"]
    if defeated is not None and defeated != "infinity":
        if not _is_int(defeated) or defeated < 0:
            raise ValueError("defeated_countdown 必须是非负整数或 infinity")
    for field in ("energy", "countdown", "defeated_countdown"):
        value = normalized[field]
        if _is_int(value) and value > max_value:
            raise ValueError(f"{field} 数值位数不得超过 {ENTITY_MAX_STAT_DIGITS} 位")
    if normalized["level"] not in (0, 1, 2, 3):
        raise ValueError("level 必须是 0、1、2 或 3")
    color = normalized["level_color"]
    if not isinstance(color, str) or color not in LEVEL_COLORS:
        raise ValueError("level_color 非法")
    variant = normalized["frame_variant"]
    if not isinstance(variant, str) or variant not in ENTITY_FRAME_COLORS:
        raise ValueError("frame_variant 非法")
    for field in ("art_offset_x", "art_offset_y", "art_rotate"):
        if not _bounded_number(normalized[field], ENTITY_MAX_COORD):
            raise ValueError(f"{field} 必须是有限且限幅的数值")
    scale = normalized["art_scale"]
    if isinstance(scale, bool) or not isinstance(scale, (int, float)):
        raise ValueError("art_scale 必须是有限正数")
    try:
        scale = float(scale)
    except OverflowError:
        raise ValueError("art_scale 必须是有限正数") from None
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("art_scale 必须是有限正数")
    normalized["art_scale"] = scale
    return normalized


def _card_state(card: dict, state: dict) -> dict:
    entity_art = card.get("entity_art", {})
    if not isinstance(entity_art, dict):
        raise ValueError("entity_art 必须是映射")
    merged = dict(state)
    for card_key, state_key in (("offset_x", "art_offset_x"), ("offset_y", "art_offset_y"),
                                ("scale", "art_scale"), ("rotate", "art_rotate")):
        if state_key not in merged and card_key in entity_art:
            merged[state_key] = entity_art[card_key]
    normalized = validate_entity_state(merged)
    level = card.get("level")
    if "level" not in state:
        normalized["level"] = level if _is_int(level) and level in (0, 1, 2, 3) else 1
    color = card.get("level_color")
    if "level_color" not in state:
        normalized["level_color"] = (
            color if isinstance(color, str) and color in LEVEL_COLORS else "yellow")
    variant = card.get("frame_variant")
    if "frame_variant" not in state:
        normalized["frame_variant"] = (
            variant if isinstance(variant, str) and variant in ENTITY_FRAME_COLORS else "norm")
    for field in ("power", "health", "combat_power", "shield"):
        key = f"{field}_color"
        color = card.get(key)
        if key not in state and isinstance(color, str) and color in STAT_VALUE_COLORS:
            normalized[key] = color
    return normalized


def _render_level(canvas: Image.Image, lib: AssetLibrary, elem: dict,
                  state: dict) -> Image.Image:
    if state["level"] == 0 or not elem.get("enabled", True):
        return canvas
    pos = elem["pos"]
    out = _paste_element(canvas, lib.level_base(), pos,
                         (elem["base_size"], elem["base_size"]))
    nx, ny = elem.get("num_offset", [0, 0])
    return _paste_element(
        out, lib.level_num(state["level"], state["level_color"]),
        (pos[0] + nx, pos[1] + ny), (elem["num_size"], elem["num_size"]))


def _stat_icon(lib: AssetLibrary, field: str, value: int) -> Image.Image:
    if field == "combat_power":
        return lib.stat_badge("combat_power" if value > 0 else "weak")
    if field == "shield":
        return lib.stat_badge("shield" if value > 0 else "combat_fragile_2")
    return lib.stat_badge(field)


def _stat_digits(lib: AssetLibrary, elem: dict, field: str, value: int,
                 color: str | None) -> Image.Image | None:
    color = color or "white"
    digits = _render_digits(str(abs(value)), lib, elem["font_size"], color)
    if digits is None or value >= 0 or field not in ("combat_power", "shield"):
        return digits
    sign_size = elem.get("sign_size_minus", max(1, round(elem["font_size"] * 0.5)))
    sign = _render_sign(lib, "minus", sign_size, color)
    gap = max(0, round(elem.get("_sign_gap", 2)))
    out = Image.new("RGBA", (sign.width + gap + digits.width,
                             max(sign.height, digits.height)), (0, 0, 0, 0))
    out.alpha_composite(sign, (0, (out.height - sign.height) // 2))
    out.alpha_composite(digits, (sign.width + gap, (out.height - digits.height) // 2))
    return out


def _right_top_counters(state: dict) -> tuple[tuple[str, int, str], ...]:
    counters = []
    if state["energy"] is not None:
        counters.append(("energy", state["energy"], "yellow"))
    if state["defeated_countdown"] is None and state["countdown"] is not None:
        counters.append(("countdown", state["countdown"], "white"))
    return tuple(counters)


def _validate_entity_elements(elements: dict, state: dict, factor: float = 1.0,
                              include_disabled: bool = False) -> None:
    if not isinstance(elements, dict):
        raise ValueError("对局式神元素表必须是对象")
    limit_factor = max(1.0, factor)

    def bounded_pair(value) -> bool:
        return (isinstance(value, (list, tuple)) and len(value) == 2
                and all(_bounded_number(item, ENTITY_MAX_COORD * limit_factor)
                        for item in value))

    level = elements.get("level")
    if level is not None:
        if not isinstance(level, dict):
            raise ValueError("等级标元素必须是对象")
        if level.get("enabled", True):
            if not bounded_pair(level.get("pos")):
                raise ValueError("等级标 pos 必须是两个有限且限幅的数值")
            if not bounded_pair(level.get("num_offset", [0, 0])):
                raise ValueError("等级标 num_offset 必须是两个有限且限幅的数值")
            for key in ("base_size", "num_size"):
                if not _bounded_number(
                        level.get(key), ENTITY_MAX_ELEMENT_SIZE * limit_factor, True):
                    raise ValueError(f"等级标 {key} 必须是有限且限幅的正数")
    right_top_fields = {item[0] for item in _right_top_counters(state)}
    for field in ("power", "health", "combat_power", "shield",
                  "energy", "countdown", "defeated"):
        elem = elements.get(field)
        if elem is None:
            continue
        if not isinstance(elem, dict):
            raise ValueError(f"{field} 元素必须是对象")
        if not include_disabled and not elem.get("enabled", True):
            continue
        if field in ("combat_power", "shield") and state[field] == 0:
            continue
        if field in ("energy", "countdown") and field not in right_top_fields:
            continue
        if field == "defeated" and state["defeated_countdown"] is None:
            continue
        for key in ("pos", "num_offset"):
            if not bounded_pair(elem.get(key, [0, 0] if key == "num_offset" else None)):
                raise ValueError(f"{field} {key} 必须是两个有限且限幅的数值")
        if not _bounded_number(
                elem.get("icon_size"), ENTITY_MAX_ELEMENT_SIZE * limit_factor, True):
            raise ValueError(f"{field} icon_size 必须是有限且限幅的正数")
        font_size = elem.get("font_size")
        if (not _is_int(font_size)
                or not 0 < font_size <= ENTITY_MAX_FONT_SIZE * limit_factor):
            raise ValueError(f"{field} font_size 必须是有限且限幅的正整数")
        if field in ("combat_power", "shield"):
            sign_size = elem.get("sign_size_minus", max(1, round(font_size * 0.5)))
            if not _bounded_number(
                    sign_size, ENTITY_MAX_ELEMENT_SIZE * limit_factor, True):
                raise ValueError(f"{field} sign_size_minus 必须是有限且限幅的正数")
        stroke_width = elem.get("stroke_width", 1)
        if (not _bounded_number(stroke_width, ENTITY_MAX_STROKE_WIDTH * limit_factor)
                or stroke_width < 0):
            raise ValueError(f"{field} stroke_width 必须是有限且限幅的非负数")


def validate_entity_layout(layout: dict) -> None:
    """保存前校验完整对局布局；用全组件可见样例覆盖所有 counter。"""
    if not isinstance(layout, dict):
        raise ValueError("对局式神布局必须是对象")
    validate_entity_art_window(layout.get("art_window"))
    state = validate_entity_state({
        "power": 1, "health": 1, "combat_power": 1, "shield": 1,
        "energy": 0, "countdown": 0,
    })
    _validate_entity_elements(layout.get("elements"), state, include_disabled=True)
    state["defeated_countdown"] = 1
    _validate_entity_elements(layout.get("elements"), state, include_disabled=True)


def _paste_centered_ink(canvas: Image.Image, elem: dict,
                        ink: Image.Image | None) -> Image.Image:
    if ink is None:
        return canvas
    nx, ny = elem.get("num_offset", [0, 0])
    center_x = elem["pos"][0] + nx
    center_y = elem["pos"][1] + ny
    out = canvas.copy()
    out.alpha_composite(ink, (round(center_x - ink.width / 2),
                              round(center_y - ink.height / 2)))
    return out


def _render_stat(canvas: Image.Image, lib: AssetLibrary, elem: dict,
                 state: dict, digits: Image.Image | None) -> Image.Image:
    if not elem.get("enabled", True):
        return canvas
    field = elem["field"]
    value = state[field]
    if field in ("combat_power", "shield") and value == 0:
        return canvas
    out = _paste_element(canvas, _stat_icon(lib, field, value), elem["pos"],
                         (elem["icon_size"], elem["icon_size"]))
    return _paste_centered_ink(out, elem, digits)


def _render_counter(canvas: Image.Image, lib: AssetLibrary, elem: dict,
                    icon_name: str, ink: Image.Image | None) -> Image.Image:
    if not elem.get("enabled", True):
        return canvas
    out = _paste_element(canvas, lib.stat_badge(icon_name), elem["pos"],
                         (elem["icon_size"], elem["icon_size"]))
    return _paste_centered_ink(out, elem, ink)


def _entity_work_bounds(lib: AssetLibrary, elements: dict,
                        state: dict, factor: float = 1.0) -> tuple[tuple[int, int, int, int], dict]:
    _validate_entity_elements(elements, state, factor)
    limit_factor = max(1.0, factor)
    max_work_side = min(MAX_RENDER_SIDE, ENTITY_MAX_WORK_SIDE * limit_factor)
    max_work_pixels = min(MAX_RENDER_PIXELS, ENTITY_MAX_WORK_PIXELS * limit_factor ** 2)
    rects = [(0, 0, max(1, round(ENTITY_SIZE[0] * factor)),
              max(1, round(ENTITY_SIZE[1] * factor)))]
    prepared_digits = {}

    def add_centered(pos, size):
        x, y = pos
        width, height = size
        rects.append((x - width / 2, y - height / 2,
                      x + width / 2, y + height / 2))

    def checked_bounds():
        bounds = (math.floor(min(rect[0] for rect in rects)),
                  math.floor(min(rect[1] for rect in rects)),
                  math.ceil(max(rect[2] for rect in rects)),
                  math.ceil(max(rect[3] for rect in rects)))
        width, height = bounds[2] - bounds[0], bounds[3] - bounds[1]
        if width > max_work_side or height > max_work_side:
            raise ValueError("对局式神工作画布宽高超尺寸上限")
        if width * height > max_work_pixels:
            raise ValueError("对局式神工作画布面积超像素上限")
        return bounds

    def add_prepared(field, elem, ink):
        prepared_digits[field] = ink
        if ink is None:
            return
        pos = elem["pos"]
        nx, ny = elem.get("num_offset", [0, 0])
        x = round(pos[0] + nx - ink.width / 2)
        y = round(pos[1] + ny - ink.height / 2)
        rects.append((x, y, x + ink.width, y + ink.height))

    level = elements.get("level")
    if state["level"] != 0 and level is not None and level.get("enabled", True):
        pos = level["pos"]
        add_centered(pos, (level["base_size"], level["base_size"]))
        nx, ny = level.get("num_offset", [0, 0])
        add_centered((pos[0] + nx, pos[1] + ny),
                     (level["num_size"], level["num_size"]))
    for field in ("power", "health", "combat_power", "shield"):
        elem = elements.get(field)
        if elem is None or not elem.get("enabled", True):
            continue
        if field in ("combat_power", "shield") and state[field] == 0:
            continue
        add_centered(elem["pos"], (elem["icon_size"], elem["icon_size"]))
    right_top = {field: (value, color) for field, value, color in _right_top_counters(state)}
    for field in ("energy", "countdown", "defeated"):
        elem = elements.get(field)
        if elem is None or not elem.get("enabled", True):
            continue
        if field in ("energy", "countdown") and field not in right_top:
            continue
        if field == "defeated" and state["defeated_countdown"] is None:
            continue
        add_centered(elem["pos"], (elem["icon_size"], elem["icon_size"]))
    checked_bounds()
    for field in ("power", "health", "combat_power", "shield"):
        elem = elements.get(field)
        if elem is None or not elem.get("enabled", True):
            continue
        value = state[field]
        if field in ("combat_power", "shield") and value == 0:
            continue
        digits = _stat_digits(lib, elem, field, value, state[f"{field}_color"])
        add_prepared(field, elem, digits)
    for field in ("energy", "countdown", "defeated"):
        elem = elements.get(field)
        if elem is None or not elem.get("enabled", True):
            continue
        if field in ("energy", "countdown"):
            if field not in right_top:
                continue
            value, color = right_top[field]
        else:
            value = state["defeated_countdown"]
            if value is None:
                continue
            color = "white"
        if value == "infinity":
            ink = _render_infinity(lib, elem["font_size"])
        else:
            ink = _render_digits(str(value), lib, elem["font_size"], color)
        add_prepared(field, elem, ink)
    return checked_bounds(), prepared_digits


def _render_frame(art: Image.Image, origin: tuple[int, int],
                  factor: float = 1.0, variant: str = "norm") -> Image.Image:
    size = (max(1, round(ENTITY_SIZE[0] * factor)),
            max(1, round(ENTITY_SIZE[1] * factor)))
    v = lambda value: round(value * factor)
    line = max(1, v(1))
    fill, outer, inner, art_edge = ENTITY_FRAME_COLORS[variant]
    canvas = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((v(1), v(1), v(94), v(142)), radius=v(8), fill=fill)
    x, y = origin
    inner_box = (x, y, x + art.width - 1, y + art.height - 1)
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(inner_box, radius=v(6), fill=255)
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    layer.alpha_composite(art, origin)
    layer.putalpha(ImageChops.multiply(layer.getchannel("A"), mask))
    canvas = Image.alpha_composite(canvas, layer)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((v(1), v(1), v(94), v(142)), radius=v(8),
                           outline=outer, width=line)
    draw.rounded_rectangle((v(2), v(2), v(93), v(141)), radius=v(7),
                           outline=inner, width=line)
    draw.rounded_rectangle(inner_box, radius=v(6), outline=art_edge, width=line)
    return canvas


def render_entity(card: dict, state: dict, assets_dir: Path,
                  layout: dict | None = None, crop: bool = True,
                  info: dict | None = None, width: int | None = None,
                  height: int | None = None, _measure_only: bool = False) -> Image.Image:
    """渲染对局小卡；width/height 按默认紧致比例原生重绘全部元素。"""
    target_size = None
    factor = 1.0
    if (width is not None or height is not None) and not _measure_only:
        probe = render_entity(card, state, assets_dir, layout, _measure_only=True)
        target_size = resolve_target_size(probe.size, width, height)
        factor = target_size[0] / probe.width
    if not entity_eligible(card):
        raise ValueError("该卡牌类型不支持对局式神渲染")
    state = _card_state(card, state)
    entity_layout = layout if layout is not None else _DEFAULT_LAYOUT
    if not isinstance(entity_layout, dict):
        raise ValueError("对局式神布局必须是对象")
    window = entity_layout.get("art_window", _DEFAULT_LAYOUT["art_window"])
    validate_entity_art_window(window)
    elements = entity_layout.get("elements")
    if state["level"] == 0:
        elements = {}
    _validate_entity_elements(elements, state)
    if factor != 1:
        entity_layout = scale_layout(entity_layout, factor)
        for elem in (entity_layout.get("elements") or {}).values():
            if elem.get("kind") in ("stat", "counter"):
                elem["_sign_gap"] = 2 * factor
        window = entity_layout.get("art_window", _DEFAULT_LAYOUT["art_window"])
        validate_entity_art_window(window)
        elements = entity_layout.get("elements")
        if state["level"] == 0:
            elements = {}
    lib = get_library(assets_dir)
    (left, top, right, bottom), prepared_digits = _entity_work_bounds(
        lib, elements, state, factor)
    ref = artwork_ref(card)
    window_width, window_height = window["width"], window["height"]
    inner_size = (max(1, round(window_width)), max(1, round(window_height)))
    ratio = window_width / 512
    offset_x = ref["offset_x"] * ratio + state["art_offset_x"] * factor
    offset_y = (ref["offset_y"] * ratio + window["offset_y"]
                + window_height * ENTITY_ART_Y_BIAS + state["art_offset_y"] * factor)
    if window["frame_center"]:
        code = TYPE_FRAME_CODE[card["type"]]
        source_frame = _normalize_frame(lib.frame(code, card.get("frame_variant", "norm")))
        _, frame_cy = frame_art_window_center(source_frame)
        offset_y += (256 - frame_cy) * ratio
    if _measure_only:
        art = Image.new("RGBA", inner_size, (0, 0, 0, 0))
    else:
        art_ref = {**ref, "rotate": ref["rotate"] + state["art_rotate"]}
        art_card = {**card, "artwork": {**card.get("artwork", {}), "images": [art_ref]}}
        original, rotated = load_card_artwork(art_card, lib)
        art = fit_artwork(rotated, inner_size, offset_x, offset_y,
                          state["art_scale"], cover_base=original)
    center_x, center_y = window["center"]
    origin = (round(center_x - window_width / 2), round(center_y - window_height / 2))
    frame = _render_frame(art, origin, factor, state["frame_variant"])
    if state["defeated_countdown"] is not None:
        alpha = frame.getchannel("A")
        frame = ImageOps.grayscale(frame).convert("RGBA")
        frame.putalpha(alpha)
    canvas = Image.new("RGBA", (right - left, bottom - top), (0, 0, 0, 0))
    canvas.alpha_composite(frame, (-left, -top))

    def shifted(elem):
        return {**elem, "pos": [elem["pos"][0] - left, elem["pos"][1] - top]}

    if "level" in elements:
        canvas = _render_level(canvas, lib, shifted(elements["level"]), state)
    for field in ("power", "health", "combat_power", "shield"):
        if field in elements:
            canvas = _render_stat(canvas, lib, shifted(elements[field]), state,
                                  prepared_digits.get(field))
    for field, _value, _color in _right_top_counters(state):
        if field in elements:
            canvas = _render_counter(canvas, lib, shifted(elements[field]),
                                     field, prepared_digits.get(field))
    if state["defeated_countdown"] is not None and "defeated" in elements:
        canvas = _render_counter(canvas, lib, shifted(elements["defeated"]),
                                 "defeated_countdown", prepared_digits.get("defeated"))
    if not crop:
        return canvas
    bbox = canvas.getchannel("A").point(lambda value: 255 if value > 10 else 0).getbbox()
    if info is not None:
        info["crop_origin"] = ((left + bbox[0], top + bbox[1])
                               if bbox else (0, 0))
    out = canvas.crop(bbox) if bbox else canvas
    return fit_target_canvas(out, target_size) if target_size is not None else out


__all__ = ["entity_eligible", "frame_art_window_center", "render_entity",
           "validate_entity_layout", "validate_entity_state"]
