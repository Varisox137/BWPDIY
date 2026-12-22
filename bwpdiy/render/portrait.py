"""斜方框头像渲染：协战双头像、式神单头像与幻境小图。

协战双式神框（duo_frame）位于牌框左上外侧。每槽位自底向上：黑底板 back（裁可见边，其 alpha 即菱形掩膜）→ 头像（cover 适配槽位盒，
乘底板 alpha 裁菱形）→ 斜方框（portrait_highlight + 框线 frame_i）→
派系小标（复用式神派系素材 factions/{color}_{style}.png，样式随式神 faction_style、
缺省 2；无相/缺派系不画）。两槽位竖直对齐（x 一致），槽位2 只有竖直间距。
portraits 素材中底板带大范围半透明光晕，先按 alpha≥128 可见 bbox 裁边（_crop_visible）再 contain，
否则可见菱形相对底图中心偏移；高光/框线层只做 alpha>0 裁边以保持 PSD 层间配准
（框线含刻意半透明的边，阈值裁边会切断其与高光的互相对齐）。

布局元素（仅协战类型，共 14 个可调参数）：
- pos：上框底图（槽位1 基底）中心
- slot2_dy：下框底图相对上框底图中心的竖直间距（缺省 74，两框 x 恒一致）
- back_size：底图大小（等比 contain 进该边长方框，缺省 62，上下共通）
- frame_size：斜方框大小（内框+外框同一尺寸框，缺省 70，上下共通）
- frame_offset/frame_offset_2：上/下内框（框线层）各自相对本槽位底图中心的偏移
  （frame_offset_2 缺省回退 frame_offset；frame_offset 缺省 [0, 0]）
- highlight_dy_1/highlight_dy_2：上/下外框（高光层）各自相对本槽位底图中心的
  竖直偏移（缺省 0）
- faction_offset：派系标中心相对底图中心的偏移（缺省 [6, 31]，上下共通）
- faction_size：派系标大小（等比 contain，缺省 43，上下共通）
头像内容取自 card["_duo"]（web 层按 shikigami1/2 注入的所属式神卡图，内部键
不进 schema/yaml）；槽位数据缺失只画底板+框（空菱形，派系标按槽位 faction 照画，
供布局预览定位）。
"""

from pathlib import Path

from PIL import Image, ImageChops

from bwpdiy.render.artwork import fit_artwork
from bwpdiy.render.assets import AssetLibrary
from bwpdiy.render.badges import FACTION_COLOR, _paste_element, render_element
from bwpdiy.render.size import resolve_target_size, scale_layout


def _load_art_cropped(lib: AssetLibrary, path: Path, rotate) -> Image.Image:
    """载入头像卡图（复用旋转缓存），先裁 alpha 透明边再交给 cover 适配居中：
    卡图常带透明边（如 512×512 两侧留空），不裁则可见内容不居中。"""
    _, art = lib.artwork(path, rotate)
    bbox = art.getchannel("A").getbbox()
    if bbox and bbox != (0, 0, art.width, art.height):
        art = art.crop(bbox)
    return art


def _crop_visible(img: Image.Image, threshold: int = 128) -> Image.Image:
    """duo 素材使用前裁边：按 alpha≥threshold 的可见 bbox 裁剪。
    素材带大范围半透明光晕，按 alpha>0 裁边会把光晕计入、可见图形不居中。"""
    mask = img.getchannel("A").point(lambda v: 255 if v >= threshold else 0)
    bbox = mask.getbbox()
    return img.crop(bbox) if bbox else img

# 内部几何缺省（512 画布标定值；素材已按 alpha≥128 可见 bbox 裁边后 contain）
_DEFAULT_BACK_SIZE = 62     # 底图（黑底板可见菱形 65×65，等比 contain）
_DEFAULT_FRAME_SIZE = 70    # 斜方框（高光/框线可见约 68-73px，等比 contain）
_DEFAULT_SLOT2_DY = 74
_DEFAULT_FACTION_OFFSET = [6, 31]
_DEFAULT_FACTION_SIZE = 43  # 派系素材 factions/{color}_{style}.png（可见占比约 0.56）


def render_duo_frame(canvas: Image.Image, lib: AssetLibrary,
                     elem: dict, card: dict) -> Image.Image:
    p1 = elem["pos"]
    dy = elem.get("slot2_dy", _DEFAULT_SLOT2_DY)
    centers = [(round(p1[0]), round(p1[1])), (round(p1[0]), round(p1[1] + dy))]
    back_size = _size(elem, "back_size", _DEFAULT_BACK_SIZE)
    frame_size = _size(elem, "frame_size", _DEFAULT_FRAME_SIZE)
    faction_size = _size(elem, "faction_size", _DEFAULT_FACTION_SIZE)
    frame_off = elem.get("frame_offset") or [0, 0]
    frame_off_2 = elem.get("frame_offset_2") or frame_off  # 下内框缺省同上内框
    faction_off = elem.get("faction_offset") or _DEFAULT_FACTION_OFFSET
    duo = card.get("_duo")
    slots = duo if isinstance(duo, list) else []

    back = _crop_visible(lib.portrait("back"))  # 裁可见边后等比 contain 进 back_size 方框
    scale = back_size / max(back.size)
    back_box = (max(1, round(back.width * scale)), max(1, round(back.height * scale)))
    back_fit = back.resize(back_box, Image.Resampling.LANCZOS)
    out = canvas.copy()
    for i, center in enumerate(centers):
        # 底图（黑底板 + 头像菱形裁剪）
        box = (center[0] - back_box[0] // 2, center[1] - back_box[1] // 2)
        out.paste(back_fit, box, back_fit)
        slot = slots[i] if i < len(slots) else None
        if isinstance(slot, dict):
            art_ref = slot.get("art")
            if isinstance(art_ref, dict) and art_ref.get("path"):
                art = _slot_artwork(lib, art_ref, card, back_box,
                                    back_fit.getchannel("A"))
                out.alpha_composite(art, box)
        # 斜方框（内框=框线层 frame_i 按槽位偏移 frame_offset/frame_offset_2（相对各自
        # 底图中心）；外框=高光层 highlight 按槽位竖直偏移 highlight_dy_i（相对各自底图
        # 中心）；两层只做 alpha>0 裁边保持 PSD 配准；槽位2 高光 = 槽位1 旋转 180°）
        fo = frame_off if i == 0 else frame_off_2
        target = (center[0] + round(fo[0]), center[1] + round(fo[1]))
        hi = lib.portrait("portrait_highlight")
        if i == 1:
            hi = hi.transpose(Image.Transpose.ROTATE_180)
        hi_dy = round(elem.get(f"highlight_dy_{i + 1}", 0))
        out = _paste_element(out, hi, (center[0], center[1] + hi_dy),
                             (frame_size, frame_size))
        out = _paste_element(out, lib.portrait(f"frame_{i + 1}"),
                             target, (frame_size, frame_size))
        # 派系小标（复用式神派系素材，样式随式神 faction_style，缺省 2）
        if isinstance(slot, dict):
            color = FACTION_COLOR.get(slot.get("faction", ""))
            if color is not None:
                out = _paste_element(out, lib.faction(color, _faction_style(slot)),
                                     (center[0] + round(faction_off[0]),
                                      center[1] + round(faction_off[1])),
                                     (faction_size, faction_size))
    return out


def _faction_style(source: dict) -> int:
    return _coerce_faction_style(source.get("faction_style"))


def _coerce_faction_style(v) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) and v in (1, 2, 3) else 2


def _size(elem: dict, key: str, default: int, scale: float = 1) -> int:
    """尺寸键取整并钳制 [1, 4096]：布局数值无校验域，防畸形值触发巨量内存分配。"""
    try:
        n = round(float(elem.get(key, default)) * scale)
    except (TypeError, ValueError):
        n = round(default * scale)
    return min(max(n, 1), 4096)


def _portrait_side(elem: dict, scale: float, with_frame: bool) -> int:
    back_size = _size(elem, "back_size", _DEFAULT_BACK_SIZE, scale)
    frame_size = _size(elem, "frame_size", _DEFAULT_FRAME_SIZE, scale)
    faction_size = _size(elem, "faction_size", _DEFAULT_FACTION_SIZE, scale)
    frame_off = elem.get("frame_offset") or [0, 0]
    faction_off = elem.get("faction_offset") or _DEFAULT_FACTION_OFFSET
    ext = back_size // 2
    if with_frame:
        ext = max(ext,
                  frame_size // 2 + max(abs(round(frame_off[0] * scale)),
                                        abs(round(frame_off[1] * scale))),
                  faction_size // 2 + max(abs(round(faction_off[0] * scale)),
                                          abs(round(faction_off[1] * scale))))
    return min(ext, 2048) * 2 + 16


def render_portrait(lib: AssetLibrary, elem: dict, art_ref: dict | None,
                    faction: str | None, scale: float = 2,
                    faction_style: int | None = None,
                    with_frame: bool = True, width: int | None = None,
                    height: int | None = None) -> Image.Image:
    """单槽位头像合成；width/height 按当前 scale 的默认方形尺寸原生重绘。"""
    default_side = _portrait_side(elem, scale, with_frame)
    target_size = resolve_target_size((default_side, default_side), width, height)
    factor = target_size[0] / default_side if target_size is not None else 1.0
    render_scale = scale * factor
    back_size = _size(elem, "back_size", _DEFAULT_BACK_SIZE, render_scale)
    frame_size = _size(elem, "frame_size", _DEFAULT_FRAME_SIZE, render_scale)
    faction_size = _size(elem, "faction_size", _DEFAULT_FACTION_SIZE, render_scale)
    frame_off = elem.get("frame_offset") or [0, 0]
    faction_off = elem.get("faction_offset") or _DEFAULT_FACTION_OFFSET

    back = _crop_visible(lib.portrait("back"))
    bs = back_size / max(back.size)
    back_box = (max(1, round(back.width * bs)), max(1, round(back.height * bs)))
    back_fit = back.resize(back_box, Image.Resampling.LANCZOS)
    side = target_size[0] if target_size is not None else default_side
    center = (side // 2, side // 2)
    out = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    box = (center[0] - back_box[0] // 2, center[1] - back_box[1] // 2)
    out.paste(back_fit, box, back_fit)
    if isinstance(art_ref, dict) and art_ref.get("path"):
        path = Path(art_ref["path"])
        if path.is_file():
            art = _load_art_cropped(lib, path, art_ref.get("rotate", 0))
            art = fit_artwork(art, back_box, art_ref.get("offset_x", 0) * render_scale,
                              art_ref.get("offset_y", 0) * render_scale,
                              art_ref.get("scale", 1.0))
            art.putalpha(ImageChops.multiply(art.getchannel("A"),
                                             back_fit.getchannel("A")))
            out.alpha_composite(art, box)
    if not with_frame:
        return out
    out = _paste_element(out, lib.portrait("portrait_highlight"),
                         (center[0],
                          center[1] + round(elem.get("highlight_dy_1", 0) * render_scale)),
                         (frame_size, frame_size))
    out = _paste_element(out, lib.portrait("frame_1"),
                         (center[0] + round(frame_off[0] * render_scale),
                          center[1] + round(frame_off[1] * render_scale)),
                         (frame_size, frame_size))
    color = FACTION_COLOR.get(faction or "")
    if color is not None:
        style = _coerce_faction_style(faction_style)
        out = _paste_element(out, lib.faction(color, style),
                             (center[0] + round(faction_off[0] * render_scale),
                              center[1] + round(faction_off[1] * render_scale)),
                             (faction_size, faction_size))
    return out


def _field_frame_component(lib: AssetLibrary, elem: dict, art_ref: dict | None,
                           render_scale: float, with_frame: bool, glow: bool):
    """按 2 倍小图布局生成底图、卡图与银框组件。"""
    scaled = scale_layout(elem, render_scale / 2)
    back_size = _size(scaled, "back_size", 112)
    frame_size = _size(scaled, "frame_size", 134)
    frame_off = scaled.get("frame_offset") or [0, 0]
    ext = max(back_size // 2,
              frame_size // 2 + max(abs(round(frame_off[0])), abs(round(frame_off[1]))))
    side = ext * 2 + 16
    center = (side // 2, side // 2)
    back = _crop_visible(lib.portrait("back"))
    ratio = back_size / max(back.size)
    back_box = (max(1, round(back.width * ratio)), max(1, round(back.height * ratio)))
    back_fit = back.resize(back_box, Image.Resampling.LANCZOS)
    out = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    box = (center[0] - back_box[0] // 2, center[1] - back_box[1] // 2)
    out.paste(back_fit, box, back_fit)
    if isinstance(art_ref, dict) and art_ref.get("path"):
        path = Path(art_ref["path"])
        if path.is_file():
            art = _load_art_cropped(lib, path, art_ref.get("rotate", 0))
            art_scale = render_scale / 2
            art = fit_artwork(art, back_box, art_ref.get("offset_x", 0) * art_scale,
                              art_ref.get("offset_y", 0) * art_scale,
                              art_ref.get("scale", 2.0))
            art.putalpha(ImageChops.multiply(art.getchannel("A"),
                                             back_fit.getchannel("A")))
            out.alpha_composite(art, box)
    frame_reference = None
    if with_frame:
        high = lib.portrait("field_highlight")
        highlight = high
        if not glow:
            red, green, blue, alpha = high.split()
            saturation = ImageChops.subtract(
                ImageChops.lighter(ImageChops.lighter(red, green), blue),
                ImageChops.darker(ImageChops.darker(red, green), blue))
            purple = saturation.point(lambda v: 255 if v > 8 else 0)
            highlight = high.copy()
            highlight.putalpha(ImageChops.multiply(
                alpha, purple.point(lambda v: 255 - v)))
        bbox = high.getchannel("A").getbbox()
        high = high.crop(bbox)
        highlight = highlight.crop(bbox)
        target = (center[0] + round(frame_off[0]), center[1] + round(frame_off[1]))
        out = _paste_element(out, highlight, target, (frame_size, frame_size), trim=False)
        frame_reference = _paste_element(
            Image.new("RGBA", out.size, (0, 0, 0, 0)), high, target,
            (frame_size, frame_size), trim=False)
    alpha = out.getchannel("A")
    if frame_reference is not None:
        alpha = ImageChops.lighter(alpha, frame_reference.getchannel("A"))
    bbox = alpha.getbbox()
    if bbox is None:
        raise ValueError("幻境小图框布局未产生可见内容")
    anchor = (center[0] - bbox[0], center[1] - bbox[1])
    return out.crop(bbox), anchor, scaled


def _field_durability_component(lib: AssetLibrary, elem: dict, durability: int,
                                render_scale: float, with_icon: bool, with_number: bool):
    """按小图比例生成紧致耐久组件，返回组件、pos 锚点与缩放后布局。"""
    scaled = scale_layout(elem, render_scale / 2)
    if not with_icon and not with_number:
        return None, None, scaled
    icon_size = scaled["icon_size"]
    font_size = scaled["font_size"]
    num_offset = scaled.get("num_offset", [0, 0])
    group_offset = scaled.get("group_offset", [0, 0])
    digits = len(str(durability))
    span_x = (icon_size + digits * (font_size + 3)
              + abs(num_offset[0]) + abs(group_offset[0]))
    span_y = (icon_size + font_size
              + abs(num_offset[1]) + abs(group_offset[1]))
    probe_size = (max(32, round(span_x * 2 + 16)),
                  max(32, round(span_y * 2 + 16)))
    center = (probe_size[0] // 2, probe_size[1] // 2)
    original_pos = scaled.get("pos", [119, 119])
    scaled["pos"] = center
    probe = Image.new("RGBA", probe_size, (0, 0, 0, 0))
    stat_part = None if with_icon and with_number else ("icon" if with_icon else "number")
    component = render_element(probe, lib, "durability", scaled,
                               {"type": "幻境", "durability": durability}, stat_part=stat_part)
    bbox = component.getchannel("A").getbbox()
    if bbox is None:
        raise ValueError("耐久角标布局未产生可见内容")
    anchor = (center[0] - bbox[0], center[1] - bbox[1])
    scaled["pos"] = original_pos
    return component.crop(bbox), anchor, scaled


def render_field_portrait(lib: AssetLibrary, elem: dict, art_ref: dict | None,
                          durability: int, durability_elem: dict, scale: float = 2,
                          with_frame: bool = True, width: int | None = None,
                          height: int | None = None, info: dict | None = None,
                          with_icon: bool = True, with_number: bool = True,
                          glow: bool = True) -> Image.Image:
    """幻境斜方框小图：独立布局与卡图变换，可选银框泛光、耐久图标和白色数值。"""
    if (isinstance(durability, bool) or not isinstance(durability, int)
            or not 0 <= durability <= 9999999999):
        raise ValueError("耐久必须是 0–9999999999 的整数")
    if not isinstance(with_icon, bool) or not isinstance(with_number, bool):
        raise ValueError("幻境图标与数值开关必须是布尔值")
    if not isinstance(glow, bool):
        raise ValueError("紫光泛光必须是布尔值")

    def draw(render_scale: float, exact_side: int | None = None):
        base, base_anchor, base_layout = _field_frame_component(
            lib, elem, art_ref, render_scale, with_frame, glow)
        stat, stat_anchor, stat_layout = _field_durability_component(
            lib, durability_elem, durability, render_scale, with_icon, with_number)
        base_pos = base_layout.get("pos", [91, 91])
        base_box = [base_pos[0] - base_anchor[0], base_pos[1] - base_anchor[1]]
        base_box += [base_box[0] + base.width, base_box[1] + base.height]
        boxes = [base_box]
        if stat is not None:
            stat_pos = stat_layout["pos"]
            stat_box = [stat_pos[0] - stat_anchor[0], stat_pos[1] - stat_anchor[1]]
            stat_box += [stat_box[0] + stat.width, stat_box[1] + stat.height]
            boxes.append(stat_box)
        reference = 91 * render_scale / 2
        ext = max(abs(value - reference) for box in boxes for value in box)
        side = exact_side or max(1, round(ext * 2 + 16))
        shift = side / 2 - reference
        out = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        out.alpha_composite(base, (round(shift + base_box[0]),
                                   round(shift + base_box[1])))
        if stat is not None:
            out.alpha_composite(stat, (round(shift + stat_box[0]),
                                       round(shift + stat_box[1])))
        return out, (-shift, -shift)

    default, origin = draw(scale)
    target = resolve_target_size(default.size, width, height)
    if target is not None:
        default, origin = draw(scale * target[0] / default.width, target[0])
    if info is not None:
        info["crop_origin"] = [round(origin[0]), round(origin[1])]
    return default


def _slot_artwork(lib: AssetLibrary, ref: dict, card: dict,
                  slot_box: tuple[int, int], mask: Image.Image) -> Image.Image:
    """槽位头像：复用卡图加载缓存与 cover 适配（目标尺寸=槽位盒），底板 alpha 作菱形掩膜。"""
    path = Path(ref["path"])
    if not path.is_absolute():
        path = Path(card.get("_base_dir", ".")) / path
    if not path.is_file():
        raise FileNotFoundError(f"双式神框头像缺失: {path}")
    art = _load_art_cropped(lib, path, ref.get("rotate", 0))
    art = fit_artwork(art, slot_box, ref.get("offset_x", 0), ref.get("offset_y", 0),
                      ref.get("scale", 1.0))
    art.putalpha(ImageChops.multiply(art.getchannel("A"), mask))
    return art
