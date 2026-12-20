import math

from PIL import Image, ImageChops, ImageFilter
import pytest

from bwpdiy.render.assets import AssetLibrary
from bwpdiy.render.text import TEXT_FILL, draw_region, fit_in_region


def _wrapped_plain(lib, text, width_text="甲乙"):
    from bwpdiy.render.text import _layout_at_size, _plain, parse_items
    font = lib.font("desc", 36)
    width = math.ceil(font.getlength(width_text)) + 1
    region = rect_region(0, 0, width, 200)
    lines = _layout_at_size(parse_items(text), font, region, True, lib=lib)
    return [_plain(line) for line, _, _ in lines]


def test_line_width_uses_tight_text_mask_and_avoids_unneeded_wrap(assets_dir):
    from bwpdiy.render.text import _line_width, parse_items
    lib = AssetLibrary(assets_dir)
    font36 = lib.font("desc", 36)
    text = "甲乙，"
    ink = font36.getmask(text).getbbox()
    tight_width = ink[2] - ink[0]
    assert tight_width < font36.getlength(text)
    assert _line_width(parse_items(text), font36, {}) == tight_width
    region = rect_region(0, 0, math.ceil(tight_width) + 9, 200, font_range=[36, 36])
    font, lines = fit_in_region(text, region, lib)
    assert font.size == 36
    assert [line for line, _, _ in lines] == [text]


def test_draw_region_centers_tight_ink_instead_of_advance(assets_dir):
    lib = AssetLibrary(assets_dir)
    region = rect_region(56, 100, 456, 300, font_range=[36, 36])
    img = draw_region(canvas(), lib, "甲乙，", region)
    ink = img.getchannel("A").getbbox()
    assert abs((ink[0] + ink[2]) / 2 - region["center"][0]) <= 1


def test_wrap_moves_previous_char_with_punctuation(assets_dir):
    lib = AssetLibrary(assets_dir)
    assert _wrapped_plain(lib, "甲乙，丙") == ["甲", "乙，", "丙"]
    assert _wrapped_plain(lib, "甲乙。”丙", "甲乙。") == ["甲", "乙。”", "丙"]
    assert _wrapped_plain(lib, "甲\n，乙") == ["甲", "，乙"]  # 显式换行不改写
    font = lib.font("desc", 36)
    for text, width_text in (("甲乙，丙", "甲乙"), ("甲乙。”丙", "甲乙。")):
        width = math.ceil(font.getlength(width_text)) + 1
        assert all(font.getlength(line) <= width
                   for line in _wrapped_plain(lib, text, width_text))


def test_wrap_carries_icon_before_punctuation(assets_dir):
    from bwpdiy.render.text import _icon_widths, _layout_at_size, _line_width, parse_items
    lib = AssetLibrary(assets_dir)
    font = lib.font("desc", 36)
    items = parse_items("甲#ll，")
    icon_w = _icon_widths(items, font, lib, None)
    width = math.ceil(_line_width(items[:-1], font, icon_w)) + 1
    region = rect_region(0, 0, width, 200)
    lines = _layout_at_size(items, font, region, True, lib=lib)
    assert [[(kind, value) for kind, value, _ in line] for line, _, _ in lines] == [
        [("char", "甲")], [("icon", "ll"), ("char", "，")]]
    assert all(_line_width(line, font, icon_w) <= width for line, _, _ in lines)


def test_wrap_punctuation_respects_obstacle_span(assets_dir):
    from bwpdiy.render.geometry import mask_row_runs
    from bwpdiy.render.text import _icon_widths, _layout_at_size, _line_width, _plain, parse_items
    lib = AssetLibrary(assets_dir)
    font = lib.font("desc", 36)
    width = math.ceil(font.getlength("甲乙")) + 1
    region = rect_region(0, 0, width + 8, 200)
    mask = ink_mask([(width + 4, 0, width + 8, 200)])
    runs = mask_row_runs(mask)
    items = parse_items("甲乙，")
    lines = _layout_at_size(items, font, region, True, runs, lib=lib)
    assert [_plain(line) for line, _, _ in lines] == ["甲", "乙，"]
    icon_w = _icon_widths(items, font, lib, None)
    assert all(_line_width(line, font, icon_w) <= width for line, _, _ in lines)


def test_fit_preserves_font_size_when_carrying_punctuation(assets_dir):
    lib = AssetLibrary(assets_dir)
    font36 = lib.font("desc", 36)
    width = math.ceil(font36.getlength("甲乙")) + 1
    font, lines = fit_in_region("甲乙，", rect_region(0, 0, width, 200), lib)
    assert font.size == 36
    assert [text for text, _, _ in lines] == ["甲", "乙，"]


def test_wrap_rejects_carried_group_too_wide_for_new_line(assets_dir):
    from bwpdiy.render.text import _layout_at_size, _line_width, parse_items
    lib = AssetLibrary(assets_dir)
    font = lib.font("desc", 36)
    region = rect_region(0, 0, 40, 200)
    assert (_line_width(parse_items("i甲"), font, {}) <= 40
            < _line_width(parse_items("甲，"), font, {}))
    assert _layout_at_size(parse_items("i甲，"), font, region, True, lib=lib) is None


def test_smart_balances_line_lengths_by_narrowing_temporary_region(assets_dir):
    lib = AssetLibrary(assets_dir)
    font36 = lib.font("desc", 36)
    region = rect_region(100, 100, 100 + math.ceil(font36.getlength("甲乙丙丁戊己")) + 1,
                         300, font_range=[36, 36])
    original_width = region["width"]
    font, lines = fit_in_region("甲乙丙丁戊己庚辛壬癸", region, lib, text_layout="smart")
    assert font.size == 36
    assert [line for line, _, _ in lines] == ["甲乙丙丁戊", "己庚辛壬癸"]
    assert region["width"] == original_width


def test_smart_narrowing_prefers_fewer_lines_at_same_font(assets_dir, monkeypatch):
    """缩宽搜索若发现更少行数，应重新以其为基准，而非坚持首次排版的行数。"""
    from bwpdiy.render.text import _fit, parse_items
    lib = AssetLibrary(assets_dir)
    region = rect_region(0, 0, 200, 300, font_range=[24, 24])

    def fake_layout(candidate, font, target_region, wrap, row_runs, **kwargs):
        count = 2 if target_region["width"] <= 100 else 3
        return [(candidate[:1], 100, 150 + i * 30) for i in range(count)]

    monkeypatch.setattr("bwpdiy.render.text._layout_at_size", fake_layout)
    fitted = _fit(parse_items("甲乙丙丁"), region, lib, None, text_layout="smart")
    assert fitted is not None
    assert fitted[0].size == 24
    assert len(fitted[1]) == 2


def test_smart_vertical_offsets_choose_fewest_lines(assets_dir, monkeypatch):
    """避让角标的竖直候选也以行数优先，不能采用第一个仅可排下的位置。"""
    from bwpdiy.render.text import _fit, parse_items
    lib = AssetLibrary(assets_dir)
    region = rect_region(0, 0, 200, 300, font_range=[24, 24])

    def fake_layout(candidate, font, target_region, wrap, row_runs, dy=0, **kwargs):
        count = 2 if dy >= 1 else 3
        return [(candidate[:1], 100, 150 + i * 30) for i in range(count)]

    monkeypatch.setattr("bwpdiy.render.text._layout_at_size", fake_layout)
    fitted = _fit(parse_items("甲乙丙丁"), region, lib, {0: ((0, 0),)}, text_layout="smart")
    assert fitted is not None
    assert len(fitted[1]) == 2


def test_smart_vertical_padding_precedes_line_imbalance(assets_dir):
    """同字号同行数时，上下留白均衡先于行宽不均衡度。"""
    from bwpdiy.render.text import _candidate_score, parse_items
    lib = AssetLibrary(assets_dir)
    font = lib.font("desc", 24)
    region = rect_region(0, 50, 200, 150, font_range=[24, 24])

    def lines(texts, centers):
        return [(parse_items(text), 100, cy) for text, cy in zip(texts, centers)]

    balanced = lines(["甲", "甲乙丙丁"], [80, 120])
    imbalanced = lines(["甲乙", "甲乙"], [70, 110])
    common = (font, region, lib, None, 1, False)
    assert _candidate_score(balanced, *common, 0) < _candidate_score(
        imbalanced, *common, 1)


def test_smart_narrowing_does_not_worsen_vertical_padding(assets_dir, monkeypatch):
    """更窄文本区若破坏上下留白均衡，不应仅凭断行罚项相同而胜出。"""
    from bwpdiy.render.text import _fit, parse_items
    lib = AssetLibrary(assets_dir)
    region = rect_region(0, 0, 200, 300, font_range=[24, 24])

    def fake_layout(candidate, font, target_region, wrap, row_runs, **kwargs):
        return [(candidate[:1], 100, target_region["width"]),
                (candidate[1:2], 100, target_region["width"])]

    monkeypatch.setattr("bwpdiy.render.text._layout_at_size", fake_layout)
    monkeypatch.setattr(
        "bwpdiy.render.text._vertical_padding_delta",
        lambda lines, font, region, *args: 0 if lines[0][2] >= 200 else 10,
    )
    fitted = _fit(parse_items("甲乙"), region, lib, None, text_layout="smart")
    assert fitted is not None
    assert fitted[1][0][2] == 200


def test_smart_wrap_keeps_highlight_on_one_line_without_extra_line(assets_dir):
    lib = AssetLibrary(assets_dir)
    font36 = lib.font("desc", 36)
    region = rect_region(0, 0, math.ceil(font36.getlength("甲乙丙")) + 9, 200,
                         font_range=[36, 36])
    font, lines = fit_in_region("甲乙[[丙丁]]戊", region, lib, text_layout="smart")
    assert font.size == 36
    assert [text for text, _, _ in lines] == ["甲乙", "丙丁戊"]


def test_smart_wrap_closing_punctuation_precedes_highlight(assets_dir):
    lib = AssetLibrary(assets_dir)
    font36 = lib.font("desc", 36)
    region = rect_region(0, 0, math.ceil(font36.getlength("甲乙丙丁")) + 1, 200,
                         font_range=[36, 36])
    font, lines = fit_in_region("甲乙[[丙丁]]，戊", region, lib, text_layout="smart")
    assert font.size == 36
    assert [text for text, _, _ in lines] == ["甲乙丙", "丁，戊"]


def test_smart_wrap_opening_punctuation_precedes_highlight(assets_dir):
    lib = AssetLibrary(assets_dir)
    font36 = lib.font("desc", 36)
    region = rect_region(0, 0, math.ceil(font36.getlength("甲乙丙")) + 1, 200,
                         font_range=[36, 36])
    font, lines = fit_in_region("甲[[乙“丙]]", region, lib, text_layout="smart")
    assert font.size == 36
    assert [text for text, _, _ in lines] == ["甲乙", "“丙"]


def test_line_punctuation_sets_do_not_overlap():
    from bwpdiy.render.text import _NO_LINE_END, _NO_LINE_START
    assert _NO_LINE_START.isdisjoint(_NO_LINE_END)


@pytest.mark.parametrize("symbol", ["≥", "≤", "“", "‘", '"', "'", "［", "｛"])
def test_smart_wrap_avoids_opening_symbol_at_line_end(assets_dir, symbol):
    from bwpdiy.render.text import _icon_widths, _line_width, parse_items
    lib = AssetLibrary(assets_dir)
    font36 = lib.font("desc", 36)
    items = parse_items(f"甲乙{symbol}丙")
    width = math.ceil(_line_width(items[:-1], font36, _icon_widths(items, font36, lib, None))) + 1
    region = rect_region(0, 0, width, 200, font_range=[36, 36])
    font, lines = fit_in_region(f"甲乙{symbol}丙", region, lib, text_layout="smart")
    assert font.size == 36
    assert [text for text, _, _ in lines] == ["甲乙", f"{symbol}丙"]


def test_smart_wrap_avoids_icon_at_line_start_without_extra_line(assets_dir):
    from bwpdiy.render.text import _icon_widths, _layout_at_size, _line_width, parse_items
    lib = AssetLibrary(assets_dir)
    font36 = lib.font("desc", 36)
    items = parse_items("甲乙#ll")
    icon_w = _icon_widths(items, font36, lib, None)
    width = math.ceil(_line_width(items[1:], font36, icon_w)) + 1
    region = rect_region(0, 0, width, 200)
    lines = _layout_at_size(items, font36, region, True, lib=lib, aesthetic=True)
    assert [[(kind, value) for kind, value, _ in line] for line, _, _ in lines] == [
        [("char", "甲")], [("char", "乙"), ("icon", "ll")]]


def test_smart_wrap_allows_split_highlight_when_avoidance_adds_a_line(assets_dir):
    lib = AssetLibrary(assets_dir)
    font36 = lib.font("desc", 36)
    region = rect_region(0, 0, math.ceil(font36.getlength("甲乙")) + 1, 200,
                         font_range=[36, 36])
    font, lines = fit_in_region("甲[[乙丙]]丁", region, lib, text_layout="smart")
    assert font.size == 36
    assert [text for text, _, _ in lines] == ["甲乙", "丙丁"]


def canvas():
    return Image.new("RGBA", (512, 512), (0, 0, 0, 0))


def ink_mask(rects, size=(512, 512)):
    """L 掩膜：rects 为 (x0, y0, x1, y1) 半开区间实心墨迹。"""
    mask = Image.new("L", size, 0)
    for r in rects:
        mask.paste(255, r)
    return mask


def rect_region(x0, y0, x1, y1, **kw):
    region = {"center": [(x0 + x1) / 2, (y0 + y1) / 2],
              "width": x1 - x0, "height": y1 - y0,
              "font_range": [36, 12], "wrap": True, "font": "desc"}
    region.update(kw)
    return region


def test_fit_rect_single_line(assets_dir):
    lib = AssetLibrary(assets_dir)
    font, lines = fit_in_region("短句", rect_region(100, 100, 400, 200), lib)
    assert len(lines) == 1
    text, cx, cy = lines[0]
    assert text == "短句" and abs(cx - 250) < 1e-6


def test_fit_wraps_and_shrinks(assets_dir):
    lib = AssetLibrary(assets_dir)
    long = "这是一段非常非常长的描述文本需要换行并且缩小字号才能排下" * 3
    font, lines = fit_in_region(long, rect_region(100, 100, 300, 300), lib)
    assert len(lines) > 1 and font.size < 36


def test_fit_nowrap_single_line(assets_dir):
    lib = AssetLibrary(assets_dir)
    region = rect_region(100, 100, 400, 160, wrap=False, font="name")
    font, lines = fit_in_region("卡牌名", region, lib)
    assert len(lines) == 1


def test_draw_region_renders_pixels(assets_dir):
    lib = AssetLibrary(assets_dir)
    img = draw_region(canvas(), lib, "渲染测试", rect_region(100, 100, 400, 200))
    assert sum(1 for p in img.getdata() if p[3] > 0) > 50


def test_obstacles_sealing_line_returns_none(assets_dir):
    # 双侧墨迹把中间行 y 带完全封死（收窄后宽度 ≤0）：fit 返回 None，draw 强排兜底不抛异常
    lib = AssetLibrary(assets_dir)
    text = "障碍封死回归测试文本内容需要足够长才能排到被封死的行。" * 4
    region = rect_region(100, 100, 400, 400)
    mask = ink_mask([(100, 150, 260, 350), (260, 150, 400, 350)])
    assert fit_in_region(text, region, lib, obstacle_mask=mask) is None
    img = draw_region(canvas(), lib, text, region, obstacle_mask=mask)
    assert img is not None


def test_explicit_newline_forces_break(assets_dir):
    """显式 \n 强制断行：每段内再自动换行、逐行居中。"""
    lib = AssetLibrary(assets_dir)
    font, lines = fit_in_region("第一行\n第二行", rect_region(100, 100, 400, 200), lib)
    assert [l[0] for l in lines] == ["第一行", "第二行"]
    assert lines[0][2] < lines[1][2]  # 第二行在下方


def test_consecutive_newlines_merged(assets_dir):
    """连续 \n 合并为一个换行（不产生空行）。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(100, 100, 400, 200)
    font, lines = fit_in_region("甲\n\n\n乙", region, lib)
    assert [l[0] for l in lines] == ["甲", "乙"]
    img = draw_region(canvas(), lib, "甲\n\n乙", region)
    assert sum(1 for p in img.getdata() if p[3] > 0) > 50


def test_obstacles_narrow_bottom_lines(assets_dir):
    # 底部左右有数值标墨迹：长描述末尾几行可用宽度应变窄（行数增多或末行更短）
    lib = AssetLibrary(assets_dir)
    text = "这是一段用于验证障碍避让的长描述文本，需要排很多行才能放下。" * 4
    region = rect_region(100, 100, 400, 400)
    mask = ink_mask([(100, 350, 160, 400), (340, 350, 400, 400)])
    font, lines = fit_in_region(text, region, lib, obstacle_mask=mask)
    assert lines is not None
    bottom = [l for l in lines if l[2] > 350]
    top = [l for l in lines if l[2] < 300]
    assert bottom and top
    assert max(font.getlength(l[0]) for l in bottom) < max(font.getlength(l[0]) for l in top)


# ---------- 墨迹避让：掩膜口径取代矩形 bbox ----------

def test_ink_mask_avoidance_wider_than_bbox(assets_dir):
    """贴图带透明边场景：真实墨迹避让比 bbox 避让显著更宽（同行可用更大字号）。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(100, 360, 400, 400, wrap=False)
    font36 = lib.font("desc", 36)
    # bbox 口径（含透明边，墨迹占 x105..125 但组件矩形到 x180）把可用宽压到 216，
    # 墨迹口径只压到 271；造一段宽度落在两者之间的文本
    text = ""
    while font36.getlength(text + "测") <= 216:
        text += "测"
    text += "测"
    assert 216 < font36.getlength(text) <= 271, "字体度量变化导致窗口失效，需重选窗口"
    ink = ink_mask([(105, 360, 125, 400)])
    bbox = ink_mask([(100, 360, 180, 400)])
    # 直接测排版层口径（fit 层另有末行居中/锚点上移验收，与宽窄口径无关）：
    # 墨迹口径 36 号排得下；bbox 口径（右缘到 x180+4）排不下
    from bwpdiy.render.geometry import mask_row_runs
    from bwpdiy.render.text import _layout_at_size, parse_items
    chars = parse_items(text)
    assert _layout_at_size(chars, font36, region, region["wrap"],
                           mask_row_runs(ink)) is not None
    assert _layout_at_size(chars, font36, region, region["wrap"],
                           mask_row_runs(bbox)) is None


def test_no_obstacle_mask_keeps_full_width(assets_dir):
    """无角标 / 空掩膜：回退全宽，行中心即区域中心。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(100, 100, 400, 200)
    empty = Image.new("L", (512, 512), 0)
    for mask in (None, empty):
        font, lines = fit_in_region("回退全宽验证", region, lib, obstacle_mask=mask)
        assert len(lines) == 1 and abs(lines[0][1] - 250) < 1e-6


def test_obstacle_gap_field(assets_dir):
    """desc 文本区可选字段 obstacle_gap 覆盖缺省 4：gap 越大行可用区间越窄；
    行默认以区域中心居中，实际宽度触到收窄边界时才最小平移避让。"""
    lib = AssetLibrary(assets_dir)
    mask = ink_mask([(105, 360, 125, 400)])  # 行带内墨迹右缘 x=125
    base = rect_region(100, 360, 400, 400, wrap=False)  # 区域中心 cx=250
    # 短行：不触界，保持区域中心居中，与 gap 无关（旧口径：收窄 span 内居中会偏移）
    for kw in ({}, {"obstacle_gap": 4}, {"obstacle_gap": 10}):
        font, lines = fit_in_region("验证间距", dict(base, **kw), lib, obstacle_mask=mask)
        assert abs(lines[0][1] - 250) < 1e-6
    # 长行：宽度顶到收窄 span 左界时按边界最小平移，gap 越大平移越多
    font36 = lib.font("desc", 36)
    text = ""
    while font36.getlength(text + "测") <= 242:  # 242=触界阈值 2×(250-129)
        text += "测"
    text += "测"
    assert 242 < font36.getlength(text) <= 265, "字体度量变化导致窗口失效，需重选窗口"
    # 触界平移是排版层（_layout_at_size）口径；fit 层会先尝试锚点上移/缩字号避免触界
    from bwpdiy.render.geometry import mask_row_runs
    from bwpdiy.render.text import _layout_at_size, _line_width, parse_items
    runs = mask_row_runs(mask)
    chars = parse_items(text)
    half = _line_width(chars, font36, {}) / 2
    lines = _layout_at_size(chars, font36, dict(base), False, runs)
    assert abs(lines[0][1] - (129 + half)) < 1e-6  # 左界 125+4
    lines = _layout_at_size(chars, font36, dict(base, obstacle_gap=10), False, runs)
    assert abs(lines[0][1] - (135 + half)) < 1e-6  # 左界 125+10


def test_gap_between_text_and_obstacle_ink(assets_dir):
    """gap 语义：竖直贴邻（≤1px）的行之间，描述墨迹与角标墨迹横向相距 ≥ obstacle_gap（缺省 4）。"""
    from bwpdiy.render.geometry import mask_row_runs
    lib = AssetLibrary(assets_dir)
    region = rect_region(100, 300, 400, 380)
    mask = ink_mask([(100, 320, 200, 380)])
    text = "描述文本避让验证需要足够长度填满收窄后的行宽。" * 2
    img = draw_region(canvas(), lib, text, region, obstacle_mask=mask)
    text_ink = img.getchannel("A").point(lambda v: 255 if v > 10 else 0)
    text_runs = mask_row_runs(text_ink)
    obstacle_runs = mask_row_runs(mask)
    gap = 4
    for y, truns in text_runs.items():
        for dy in (-1, 0, 1):  # 竖直避让 1px：只看竖直贴邻行
            for sx0, sx1 in obstacle_runs.get(y + dy, ()):
                for tx0, tx1 in truns:
                    assert tx1 + gap <= sx0 or sx1 + gap <= tx0


# ---------- 竖直居中 ----------

def test_vertical_center_single_line(assets_dir):
    lib = AssetLibrary(assets_dir)
    font, lines = fit_in_region("短句", rect_region(100, 100, 400, 200), lib)
    assert len(lines) == 1 and abs(lines[0][2] - 150) < 1e-6


def test_vertical_center_multiline(assets_dir):
    lib = AssetLibrary(assets_dir)
    text = "这是一段非常非常长的描述文本需要换行并且缩小字号才能排下" * 3
    font, lines = fit_in_region(text, rect_region(100, 100, 300, 300), lib)
    assert len(lines) > 1
    assert abs((lines[0][2] + lines[-1][2]) / 2 - 200) <= 1


def test_center_offset_shifts_anchor(assets_dir):
    """desc 文本区 center_offset：平移居中锚点（水平逐行居中与竖直整体居中的基准），
    区域边界/行宽不变——缺省 [0,0] 与无键行为一致。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(100, 100, 400, 200)  # 中心 (250, 150)
    font, lines = fit_in_region("短句", region, lib)
    assert abs(lines[0][1] - 250) < 1e-6 and abs(lines[0][2] - 150) < 1e-6
    # 锚点右移 20、下移 10：单行中心随之平移
    shifted = fit_in_region("短句", dict(region, center_offset=[20, 10]), lib)
    assert abs(shifted[1][0][1] - 270) < 1e-6 and abs(shifted[1][0][2] - 160) < 1e-6
    # 显式 [0,0] == 缺省
    zero = fit_in_region("短句", dict(region, center_offset=[0, 0]), lib)
    assert abs(zero[1][0][1] - 250) < 1e-6 and abs(zero[1][0][2] - 150) < 1e-6
    # 锚点偏移不改变区域边界：下移 60 时单行底边出底界（y_bottom=200）→ 排版失败 None
    assert fit_in_region("短句", dict(region, center_offset=[0, 60]), lib) is None


def test_fit_lifts_anchor_to_recenter_last_line(assets_dir):
    """末行被右下角障碍挤偏时：fit 先逐 px 上移居中锚点（≤半行高）救回末行居中，
    不行才缩字号。"""
    from bwpdiy.render.geometry import mask_row_runs
    from bwpdiy.render.text import _layout_at_size, parse_items
    lib = AssetLibrary(assets_dir)
    region = rect_region(100, 300, 400, 420)  # 中心 (250,360)
    mask = ink_mask([(300, 390, 400, 420)])  # 右下角墨迹块
    text = "第一行文本内容\n第二行居中验证"
    font, lines = fit_in_region(text, region, lib, obstacle_mask=mask)
    assert lines is not None and len(lines) == 2
    assert abs(lines[-1][1] - 250) < 1e-6  # 末行回中
    # 同字号锚点不上移时末行被挤偏（证明确为上移救回，而非字号缩小顺带解决）
    raw = _layout_at_size(parse_items(text), font, region, region["wrap"], mask_row_runs(mask))
    assert raw is None or abs(raw[-1][1] - 250) > 1e-6


def test_fit_recenters_any_line_not_just_last(assets_dir):
    """默认位置有行被挤偏时仍可上移寻找全居中解，同字号更多行解优先于降字号。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(100, 280, 400, 440)  # 中心 (250,360)
    mask = ink_mask([(340, 342, 400, 378)])   # 右侧中间墨迹块：只覆盖中间行的 y 带
    text = "第一行文本内容\n第二行居中验证内容\n第三行文本内容"
    font, lines = fit_in_region(text, region, lib, obstacle_mask=mask)
    assert font.size == 32
    assert lines is not None and len(lines) == 4
    assert all(abs(cx - 250) < 1e-6 for _, cx, _ in lines)


def test_vertical_center_with_obstacles(assets_dir):
    """有角标墨迹时：末行须保持水平居中（锚点按需自动上移），块整体不出区域。"""
    lib = AssetLibrary(assets_dir)
    text = "这是一段用于验证竖直居中的长描述文本，需要排很多行才能放下。" * 3
    region = rect_region(100, 100, 400, 400)
    mask = ink_mask([(100, 350, 160, 400), (340, 350, 400, 400)])
    font, lines = fit_in_region(text, region, lib, obstacle_mask=mask)
    assert len(lines) > 1
    assert abs(lines[-1][1] - 250) < 1e-6  # 末行水平居中（锚点已按需上移）
    assert lines[0][2] >= 100 and lines[-1][2] <= 400  # 块不出区域


# ---------- 内嵌图标（#xx） ----------

def test_bounty_icon_code():
    from bwpdiy.render.text import ICON_CODES
    assert ICON_CODES["sj"] == "bounty"


def test_parse_items_icon_codes():
    from bwpdiy.render.text import parse_items
    # 纯文本：全 char 项
    assert parse_items("甲乙") == [("char", "甲", False), ("char", "乙", False)]
    # #ll → icon 项，记号本身不进入字符流
    assert parse_items("获得#ll点力量") == [
        ("char", "获", False), ("char", "得", False), ("icon", "ll", False),
        ("char", "点", False), ("char", "力", False), ("char", "量", False)]
    # 代码不区分大小写
    assert parse_items("#LL") == [("icon", "ll", False)]
    # 关键字段内的图标继承 kw 标记
    assert parse_items("[[#ll]]") == [("icon", "ll", True)]
    # '#' 后非两个英文字母：字面字符
    assert parse_items("#1")[0] == ("char", "#", False)
    # 未知代码报错
    with pytest.raises(ValueError, match="图标代码未知"):
        parse_items("#xx")


def test_draw_region_inline_icon(assets_dir):
    """行内图标参与排版并绘制：同字号下墨迹多于纯文本；fit 行文本不含图标项。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(100, 100, 400, 200)
    ink = lambda img: sum(1 for p in img.getdata() if p[3] > 0)
    plain = draw_region(canvas(), lib, "测试图标", region)
    with_icon = draw_region(canvas(), lib, "测试#ll图标", region)
    assert ink(with_icon) > ink(plain)
    font, lines = fit_in_region("测试#ll图标", region, lib)
    assert lines[0][0] == "测试图标"  # 行纯文本不含图标记号


@pytest.mark.parametrize("code, stem", [
    ("hl", "faction_red_1"),
    ("cy", "faction_green_1"),
    ("ql", "faction_blue_1"),
    ("zy", "faction_purple_1"),
])
def test_faction_icons_default_to_style_one(assets_dir, monkeypatch, code, stem):
    """缺省样式：未指定条目样式时派系与墨染框都使用 _1，不读取无编号/_black 资源。"""
    from bwpdiy.render.text import _icon_image
    lib = AssetLibrary(assets_dir)
    names = []
    original = lib.icon
    monkeypatch.setattr(lib, "icon", lambda name: names.append(name) or original(name))
    normal = _icon_image(code, lib, None)
    black = _icon_image(code, lib, "black")
    assert names == [stem, stem]
    assert normal.tobytes() == black.tobytes()


@pytest.mark.parametrize("code, stem", [
    ("hl", "faction_red"),
    ("cy", "faction_green"),
    ("ql", "faction_blue"),
    ("zy", "faction_purple"),
])
def test_inline_faction_style_selects_variant(assets_dir, monkeypatch, code, stem):
    from bwpdiy.render.text import _icon_image
    lib = AssetLibrary(assets_dir)
    calls = []
    original = lib.icon
    monkeypatch.setattr(lib, "icon", lambda name: calls.append(name) or original(name))
    one = _icon_image(code, lib, None, 1)
    three = _icon_image(code, lib, "black", 3)
    assert calls == [f"{stem}_1", f"{stem}_3"]
    assert one.tobytes() != three.tobytes()
    with pytest.raises(ValueError, match="inline_faction_style"):
        _icon_image(code, lib, None, 4)


def test_inline_faction_style_leaves_other_icons_unchanged(assets_dir, monkeypatch):
    from bwpdiy.render.text import _icon_image
    lib = AssetLibrary(assets_dir)
    calls = []
    original = lib.icon
    monkeypatch.setattr(lib, "icon", lambda name: calls.append(name) or original(name))
    _icon_image("ll", lib, "black", 3)
    assert calls == ["power"]


def test_inline_faction_style_card_pipeline(assets_dir, monkeypatch):
    from bwpdiy.render.assets import get_library
    from bwpdiy.render.pipeline import render_card
    lib = get_library(assets_dir)
    calls = []
    original = lib.icon
    monkeypatch.setattr(lib, "icon", lambda name: calls.append(name) or original(name))
    monkeypatch.setattr("bwpdiy.render.pipeline.load_card_artwork",
                        lambda card, lib: ((744, 1039), Image.new("RGBA", (744, 1039))))
    card = {"type": "法术", "name": "测试", "level": 1, "rarity": "R",
            "shikigami": "山风", "description": "#hl", "inline_faction_style": 3}
    render_card(card, assets_dir)
    assert "faction_red_3" in calls


def test_icon_image_tight_square(assets_dir):
    """内嵌前预处理：alpha bbox 紧致裁剪后透明扩展为最紧方形 box——
    输出恒为正方形，且内容至少顶满一对对边（最紧）。"""
    from bwpdiy.render.text import _icon_image
    lib = AssetLibrary(assets_dir)
    for code in ("ll", "hl", "zl"):
        img = _icon_image(code, lib, None)
        assert img.width == img.height
        bbox = img.getchannel("A").getbbox()
        x_touch = bbox[0] == 0 and bbox[2] == img.width
        y_touch = bbox[1] == 0 and bbox[3] == img.height
        assert x_touch or y_touch


def test_icon_counts_toward_line_width(assets_dir):
    """图标宽度计入行宽（换行与逐行居中共用 _line_width）：
    nowrap 区域恰好排得下纯文本时，末尾追加图标即排版失败。"""
    from bwpdiy.render.text import _icon_widths, _layout_at_size, _line_width, parse_items
    lib = AssetLibrary(assets_dir)
    font36 = lib.font("desc", 36)
    items = parse_items("甲乙#ll")
    iw = _icon_widths(items, font36, lib, None)
    # 保留段内 advance 与图标间距，仅去掉整行最外侧的字框空白。
    left = font36.getmask("甲乙").getbbox()[0]
    assert _line_width(items, font36, iw) == font36.getlength("甲乙") + 4.5 + iw["ll"] - left
    text = "甲乙丙丁"
    w = font36.getlength(text)
    region = rect_region(0, 0, round(w) + 2, 100, wrap=False)  # 恰好排下纯文本
    assert _layout_at_size(parse_items(text), font36, region, False, lib=lib) is not None
    assert _layout_at_size(parse_items(text + "#ll"), font36, region, False, lib=lib) is None


def test_icon_text_gap_eighth_em(assets_dir):
    """图标与同行相邻文字间自动加八分之一宽空格（0.125em）；
    图标在行首/行尾时该侧无空格，图标-图标相邻不加。"""
    from bwpdiy.render.text import _icon_widths, _line_width, parse_items
    lib = AssetLibrary(assets_dir)
    font36 = lib.font("desc", 36)
    gap = 4.5  # 36 × 0.125em
    def lw(s):
        items = parse_items(s)
        return _line_width(items, font36, _icon_widths(items, font36, lib, None))
    iw = lw("#ll")
    first = font36.getmask("甲").getbbox()
    second = font36.getmask("乙").getbbox()
    pair = font36.getmask("甲乙").getbbox()
    assert lw("甲#ll乙") == font36.getlength("甲") + gap + iw + gap + second[2] - first[0]
    assert lw("#ll甲乙") == iw + gap + pair[2]                   # 行首：左侧无空格
    assert lw("甲乙#ll") == font36.getlength("甲乙") + gap + iw - pair[0]
    assert lw("#ll#ll") == 2 * iw                                 # 图标-图标：不加


def test_icon_scale_field(assets_dir):
    """desc 区 icon_scale（缺省 1.0）：图标高=字号×系数，排版宽度随系数缩小。"""
    from bwpdiy.render.text import _icon_size, _layout_at_size, parse_items
    lib = AssetLibrary(assets_dir)
    w1, h1 = _icon_size("ll", 36, lib, None)
    w2, h2 = _icon_size("ll", 36, lib, None, 0.5)
    assert (h1, h2) == (36, 18) and w2 < w1
    font36 = lib.font("desc", 36)
    items = parse_items("甲乙丙丁#ll")
    gap = 4.5  # 文字-图标八分之一宽空格
    region = rect_region(0, 0, round(font36.getlength("甲乙丙丁") + gap + w2) + 1, 100,
                         wrap=False)
    # 宽度介于「半系数」与「全系数」之间：0.5 排得下，缺省 1.0 超宽失败
    assert _layout_at_size(items, font36, dict(region, icon_scale=0.5), False, lib=lib) is not None
    assert _layout_at_size(items, font36, region, False, lib=lib) is None


# ---------- v1.8.3 三态排版与语义断行 ----------

@pytest.mark.parametrize("prefix, visible", [
    ("贯通，连击。", "贯通，连击"),
    ("[[瞬发]]，不消耗鬼火。", "瞬发，不消耗鬼火"),
    ("弹回，疾速。", "弹回，疾速"),
    ("替身，坚毅。", "替身，坚毅"),
    ("屏障，帷幕，昂扬。", "屏障，帷幕，昂扬"),
])
def test_smart_layout_separates_pure_keyword_sentence(assets_dir, prefix, visible):
    """缺少首行识别会保留句号并与后续效果混排，破坏卡牌能力分区。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(100, 100, 400, 300)
    fitted = fit_in_region(prefix + "对敌方战斗区式神造成2点伤害。", region, lib,
                           text_layout="smart")
    assert fitted is not None
    _, lines = fitted
    assert lines[0][0] == visible
    assert len(lines) > 1


@pytest.mark.parametrize("prefix", ["突袭。", "坚守。", "鼓舞。", "爆能2。", "运势4。"])
def test_smart_layout_does_not_separate_followup_abilities(assets_dir, prefix):
    """带后续效果的能力若进入白名单，会被误拆为独立首行。"""
    lib = AssetLibrary(assets_dir)
    text = prefix + "随后触发对应效果。"
    fitted = fit_in_region(text, rect_region(100, 100, 400, 300), lib,
                           text_layout="smart")
    assert fitted is not None
    assert fitted[1][0][0] != prefix[:-1]


def test_smart_layout_prefers_balanced_conditional_break(assets_dir):
    """候选评分若忽略语义断点，同两行时会保留‘条件：’挤在上一行的结果。"""
    lib = AssetLibrary(assets_dir)
    font36 = lib.font("desc", 36)
    width = math.ceil(font36.getlength("甲乙丙丁。条件：")) + 1
    region = rect_region(100, 100, 100 + width, 300)
    fitted = fit_in_region("甲乙丙丁。[[条件]]：造成伤害", region, lib,
                           text_layout="smart")
    assert fitted is not None
    assert [line[0] for line in fitted[1]] == ["甲乙丙丁。", "条件：造成伤害"]


@pytest.mark.parametrize("label", ["条件：", "增强：", "响应：", "觉醒："])
def test_smart_layout_prioritizes_fewer_lines_over_semantic_break(assets_dir, label):
    """同字号时先减少行数；语义标签不再为多一行而强制另起。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(0, 0, 260, 300, font_range=[24, 24])
    text = f"造成2点伤害。[[{label[:-1]}]]：本回合你使用过法术牌。"
    smart = fit_in_region(text, region, lib, text_layout="smart")
    wrap = fit_in_region(text, region, lib, text_layout="wrap")
    assert smart is not None and wrap is not None
    assert smart[0].size == wrap[0].size == 24
    assert len(smart[1]) == len(wrap[1]) == 2
    assert smart[1][0][0] == f"造成2点伤害。{label}"
    assert smart[1][1][0] == "本回合你使用过法术牌。"


def test_smart_balancing_does_not_force_conditional_break(assets_dir):
    """缩窄只均衡普通换行，不把低于默认宽度 35% 阈值的语义断行候选强加进来。"""
    lib = AssetLibrary(assets_dir)
    font36 = lib.font("desc", 36)
    width = math.ceil(font36.getlength("甲乙丙丁。条件：")) + 1
    region = rect_region(100, 100, 100 + width, 300)
    text = "甲。条件：造成伤害"
    smart = fit_in_region(text, region, lib, text_layout="smart")
    assert [line[0] for line in smart[1]] == ["甲。条件：", "造成伤害"]


def test_smart_dp_replans_when_row_widths_change(assets_dir, monkeypatch):
    """逐行容量变化时，首行贪心装满会封死后续行，必须允许重排。"""
    from bwpdiy.render import text as text_module
    from bwpdiy.render.text import parse_items
    wrap_paragraph = getattr(text_module, "_wrap_paragraph_dp", None)
    assert wrap_paragraph is not None
    lib = AssetLibrary(assets_dir)
    font = lib.font("desc", 24)
    items = parse_items("甲乙丙丁")
    widths = {"甲": 6, "乙": 4, "丙": 6, "丁": 6}
    monkeypatch.setattr(
        "bwpdiy.render.text._line_width",
        lambda line, font, icon_w: sum(widths[value] for _, value, _ in line),
    )
    start_y, lh, capacities = 5, 10, (10, 4, 12)
    span_at = lambda y: (0, capacities[round((y - start_y) / lh)])
    lines = wrap_paragraph(items, start_y, span_at, lh, 35, font, {})
    assert lines is not None
    assert [[value for _, value, _ in line] for line in lines] == [
        ["甲"], ["乙"], ["丙", "丁"],
    ]


def test_smart_dp_finds_larger_font_with_original_manual_paragraphs(assets_dir, monkeypatch):
    """分段重排应利用大字号六行解，不再退回小字号五行。"""
    import json
    from pathlib import Path
    from bwpdiy.render import pipeline
    from bwpdiy.render.layout import get_type_layout

    text = (
        "[[不屈]]。\n"
        "[[增强]]：若你投出累计50点骰子点数，获得+4#ll和+4#sm。\n"
        "[[增强]]：若投出累计100点骰子点数，获得+4#ll、+4#sm和[[贯通]]。"
    )
    card = {
        "type": "形态", "name": "示例", "description": text,
        "shikigami": "示例", "level": 3, "rarity": "SSR",
        "power": 8, "health": 8,
    }
    lib = AssetLibrary(assets_dir)
    layouts = json.loads(Path(
        "bwpdiy/render/default_layout.json").read_text(encoding="utf-8"))
    layout = get_type_layout(layouts, "形态")
    frame_info = {}
    pipeline._normalize_frame(lib.frame("form", "norm"), frame_info)
    layout = pipeline._to_canvas_coords(layout, *frame_info["anchor"])
    captured = {}

    def capture(canvas, lib, text, region, **kwargs):
        captured.update(region=region, kwargs=kwargs)
        return canvas

    monkeypatch.setattr(pipeline, "draw_region", capture)
    pipeline._draw_static(
        Image.new("RGBA", (512, 512), (0, 0, 0, 0)), layout, card, lib, "norm")
    kwargs = captured["kwargs"]
    fitted = fit_in_region(
        text, captured["region"], lib,
        obstacle_mask=kwargs["obstacle_mask"],
        icon_variant=kwargs["icon_variant"], text_layout="smart",
    )
    assert fitted is not None
    assert fitted[0].size == 16
    assert len(fitted[1]) == 6


def test_smart_centered_candidate_is_not_vetoed_by_off_center_fewer_line(assets_dir, monkeypatch):
    """偏心的一行不是可用结果，不应否决其他竖直位置的两行居中解。"""
    from bwpdiy.render.text import _fit, parse_items
    lib = AssetLibrary(assets_dir)
    region = rect_region(0, 0, 200, 200, font_range=[24, 24])

    def fake_layout(candidate, font, target_region, wrap, row_runs, dy=0, **kwargs):
        if dy == 0:
            return [(candidate, 0, 100)]
        return [(candidate[:1], 100, 90), (candidate[1:], 100, 110)]

    monkeypatch.setattr("bwpdiy.render.text._layout_at_size", fake_layout)
    fitted = _fit(parse_items("甲乙"), region, lib, {0: ((0, 0),)}, text_layout="smart")
    assert fitted is not None and len(fitted[1]) == 2


def test_smart_single_line_searches_vertical_padding_candidates(assets_dir, monkeypatch):
    """单行也不能在首个竖直位置提前退出，须采用留白更均衡的位置。"""
    from bwpdiy.render.text import _fit, parse_items
    lib = AssetLibrary(assets_dir)
    region = rect_region(0, 0, 200, 200, font_range=[24, 24])

    def fake_layout(candidate, font, target_region, wrap, row_runs, dy=0, **kwargs):
        return [(candidate, 100, 100 - dy)]

    monkeypatch.setattr("bwpdiy.render.text._layout_at_size", fake_layout)
    monkeypatch.setattr(
        "bwpdiy.render.text._vertical_padding_delta",
        lambda lines, *args: abs(lines[0][2] - 99),
    )
    fitted = _fit(parse_items("甲"), region, lib, {0: ((0, 0),)}, text_layout="smart")
    assert fitted is not None and fitted[1][0][2] == 99


def test_smart_dp_strictly_better_break_penalties_beat_legacy(assets_dir, monkeypatch):
    """同行数时 DP 消除图标行首罚项后必须胜出，不能盲选旧贪心路径。"""
    from bwpdiy.render.text import _break_penalties, _wrap_paragraph_dp, parse_items
    lib = AssetLibrary(assets_dir)
    font = lib.font("desc", 24)
    items = parse_items("甲甲甲#ll")
    monkeypatch.setattr(
        "bwpdiy.render.text._line_width",
        lambda line, font, icon_w: len(line),
    )
    start_y, lh, capacities = 5, 10, (2, 1, 2)
    span_at = lambda y: (0, capacities[round((y - start_y) / lh)])
    lines = _wrap_paragraph_dp(
        items, start_y, span_at, lh, 35, font, {}, aesthetic=True)
    assert lines is not None
    assert _break_penalties(lines) == (0, 0, 0, 0)
    assert lines[-1][0][0] == "char"


def test_smart_empty_and_trailing_newline_keep_legacy_behavior(assets_dir):
    """空文本无排版结果，末尾显式换行不额外产生空行。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(0, 0, 200, 200)
    assert fit_in_region("", region, lib, text_layout="smart") is None
    trailing = fit_in_region("甲\n", region, lib, text_layout="smart")
    assert trailing is not None
    assert [line for line, _, _ in trailing[1]] == ["甲"]


def test_smart_small_fonts_require_minimum_line_counts():
    """小字号只在文本确实需要足够行数时使用，避免为少行而缩得过小。"""
    from bwpdiy.render.text import _minimum_line_count
    assert [_minimum_line_count(size) for size in (24, 21, 20, 17, 16, 13, 12, 8)] == [
        1, 1, 4, 4, 5, 5, 6, 6]


def test_smart_prioritizes_larger_font_over_fewer_lines(assets_dir):
    """智能模式不再为消除孤行而主动缩小字号。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(0, 0, 250, 300, font_range=[24, 12])
    text = "对一个式神造成3点伤害"
    fitted = fit_in_region(text, region, lib, text_layout="smart")
    assert fitted is not None
    assert fitted[0].size == 24
    assert len(fitted[1]) == 2


def test_short_text_keeps_max_size_when_shrinking_cannot_remove_a_line(assets_dir):
    """缩小字号不能减少行数时仍使用最大字号，避免无收益地缩小文字。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(0, 0, 230, 300, font_range=[24, 12])
    fitted = fit_in_region("对一个式神造成3点伤害。", region, lib, text_layout="smart")
    assert fitted is not None
    assert fitted[0].size == 24


def test_text_layout_wrap_is_legacy_smart_alias(assets_dir):
    """旧 wrap 数据仍可读，但排版行为与智能模式一致。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(100, 100, 400, 300)
    text = "贯通，连击。随后造成2点伤害。"
    smart = fit_in_region(text, region, lib, text_layout="smart")
    wrap = fit_in_region(text, region, lib, text_layout="wrap")
    assert wrap == smart


def test_text_layout_off_uses_explicit_lines_and_max_font(assets_dir):
    """off 若复用自动适配，会把超宽首行换行或缩小字号。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(100, 100, 220, 300)
    fitted = fit_in_region("甲乙丙丁\n戊己", region, lib, text_layout="off")
    assert fitted is not None
    font, lines = fitted
    assert font.size == 36
    assert [line[0] for line in lines] == ["甲乙丙丁", "戊己"]


def test_text_layout_off_supports_custom_font_size(assets_dir):
    lib = AssetLibrary(assets_dir)
    region = rect_region(100, 100, 220, 300)
    fitted = fit_in_region("甲乙丙丁\n戊己", region, lib,
                           text_layout="off", text_font_size=18)
    assert fitted is not None
    assert fitted[0].size == 18
    assert [line[0] for line in fitted[1]] == ["甲乙丙丁", "戊己"]


def test_description_region_has_minimum_four_pixel_padding(assets_dir):
    """可用宽度等于文字墨迹加 7px 时，两侧各 4px 内边距会迫使文字换行。"""
    from bwpdiy.render.text import _line_width, parse_items
    lib = AssetLibrary(assets_dir)
    font = lib.font("desc", 36)
    ink_width = math.ceil(_line_width(parse_items("甲乙"), font, {}))
    fitted = fit_in_region("甲乙", rect_region(0, 0, ink_width + 7, 200), lib)
    assert fitted is not None
    assert [line[0] for line in fitted[1]] == ["甲", "乙"]


def test_text_layout_rejects_unknown_mode(assets_dir):
    """外部渲染绕过 store 时仍须拒绝未知模式，避免静默回退。"""
    lib = AssetLibrary(assets_dir)
    with pytest.raises(ValueError, match="text_layout"):
        fit_in_region("文本", rect_region(100, 100, 400, 200), lib,
                      text_layout="auto")


@pytest.mark.parametrize("size", [24, 36])
def test_line_gap_scales_with_font_size(assets_dir, size):
    """行间空白约为字高的三分之一，不再固定为 6px。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(100, 100, 400, 300, font_range=[size, size])
    font, lines = fit_in_region("第一行\n第二行", region, lib, text_layout="off")
    box = font.getbbox("国Ag")
    glyph_height = box[3] - box[1]
    assert lines[1][2] - lines[0][2] == pytest.approx(glyph_height * 4 / 3)


def test_smart_layout_line_count_priority_can_move_wrapped_semantic_break(assets_dir):
    """少行候选确定后，多行前缀可跨过增强标签，不再强制沿用旧语义断点。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(0, 0, 170, 300, font_range=[24, 24])
    fitted = fit_in_region("造成很很点伤害。[[增强]]：本回合你使用过法术牌。",
                           region, lib, text_layout="smart")
    assert fitted is not None
    assert [line[0] for line in fitted[1]] == [
        "造成很很点", "伤害。增强：", "本回合你使", "用过法术牌。"]


def test_smart_layout_reuses_repeated_line_measurements(assets_dir, monkeypatch):
    """不同搜索阶段重复出现的相同行只测量一次，避免长文本反复调用字体光栅化。"""
    from bwpdiy.render import text as text_module
    lib = AssetLibrary(assets_dir)
    font = lib.font("desc", 24)
    items = text_module.parse_items("长文本缓存测宽甲乙丙丁")
    original = text_module._text_ink_bbox
    calls = 0

    def counted(font, text):
        nonlocal calls
        calls += 1
        return original(font, text)

    monkeypatch.setattr(text_module, "_text_ink_bbox", counted)
    first = text_module._line_width(items, font, {})
    second = text_module._line_width(list(items), font, {})
    assert second == first
    assert calls == 1


def test_smart_manual_break_allows_corner_shift_without_strong_fallback(assets_dir, monkeypatch):
    """默认宽度的末行受角标影响时允许平移，不再为严格居中缩字号或异常强排。"""
    import json
    from pathlib import Path
    from bwpdiy.render import pipeline
    from bwpdiy.render.layout import get_type_layout

    text = (
        "进场和己方回合开始时，选择一个其他式神，为该式神对应牌手召唤#ll/#sm相同的"
        "八叶的复制。离场时获得一张「镜化的碎片」。\n"
        "本局游戏八叶召唤过八个不同#ll/#sm的复制时，依次重新召唤并令她们攻击敌方牌手。"
    )
    card = {
        "type": "形态", "name": "八叶镜的彼端", "description": text,
        "shikigami": "八叶", "level": 3, "rarity": "SSR", "power": 8, "health": 8,
    }
    lib = AssetLibrary(assets_dir)
    layouts = json.loads(Path(
        "bwpdiy/render/default_layout.json").read_text(encoding="utf-8"))
    layout = get_type_layout(layouts, "形态")
    frame_info = {}
    pipeline._normalize_frame(lib.frame("form", "norm"), frame_info)
    layout = pipeline._to_canvas_coords(layout, *frame_info["anchor"])
    captured = {}

    def capture(canvas, lib, text, region, **kwargs):
        captured.update(region=region, kwargs=kwargs)
        return canvas

    monkeypatch.setattr(pipeline, "draw_region", capture)
    pipeline._draw_static(
        Image.new("RGBA", (512, 512), (0, 0, 0, 0)), layout, card, lib, "norm")
    kwargs = captured["kwargs"]
    fitted = fit_in_region(
        text, captured["region"], lib,
        obstacle_mask=kwargs["obstacle_mask"],
        icon_variant=kwargs["icon_variant"], text_layout="smart",
    )
    assert fitted is not None
    assert fitted[0].size == 13
    assert len(fitted[1]) == 7
    assert all(cx == pytest.approx(256) for _, cx, _ in fitted[1][:5])
    assert all(cx < 256 for _, cx, _ in fitted[1][5:])


def test_corner_shift_does_not_make_highlight_change_font_size(assets_dir, monkeypatch):
    """仅末行受下角标影响时允许平移，高亮不应再间接改变最大可用字号。"""
    import json
    from pathlib import Path
    from bwpdiy.render import pipeline
    from bwpdiy.render.layout import get_type_layout

    text = "[[贯通]]。\n对敌方牌手造成伤害时，将八尺琼曲玉结附于大岳丸。"
    card = {
        "type": "战斗", "name": "麓鸣·穿", "description": text,
        "shikigami": "大岳丸", "level": 1, "rarity": "R", "power+": 1, "shield+": 0,
    }
    lib = AssetLibrary(assets_dir)
    layouts = json.loads(Path(
        "bwpdiy/render/default_layout.json").read_text(encoding="utf-8"))
    layout = get_type_layout(layouts, "战斗")
    frame_info = {}
    pipeline._normalize_frame(lib.frame("combat", "norm"), frame_info)
    layout = pipeline._to_canvas_coords(layout, *frame_info["anchor"])
    captured = {}

    def capture(canvas, lib, text, region, **kwargs):
        captured.update(region=region, kwargs=kwargs)
        return canvas

    monkeypatch.setattr(pipeline, "draw_region", capture)
    pipeline._draw_static(
        Image.new("RGBA", (512, 512), (0, 0, 0, 0)), layout, card, lib, "norm")
    kwargs = captured["kwargs"]

    def fit(value):
        return fit_in_region(
            value, captured["region"], lib, obstacle_mask=kwargs["obstacle_mask"],
            icon_variant=kwargs["icon_variant"], text_layout="smart")

    plain = fit(text)
    marked = fit(text.replace("八尺琼曲玉", "[[八尺琼曲玉]]"))
    assert plain is not None and marked is not None
    assert plain[0].size == marked[0].size == 24
    anchor_x = captured["region"]["center"][0]
    assert all(cx == pytest.approx(anchor_x) for _, cx, _ in plain[1][:-1])
    assert plain[1][-1][1] > anchor_x


def test_vertical_shift_precedes_narrowing_when_default_position_fails(assets_dir, monkeypatch):
    """默认竖直位置不可行而上移已有同字号解时，不再用缩宽候选替换它。"""
    from bwpdiy.render.text import _fit, parse_items
    lib = AssetLibrary(assets_dir)
    region = rect_region(0, 0, 200, 200, font_range=[24, 24])

    def fake_layout(candidate, font, target_region, wrap, row_runs, dy=0, **kwargs):
        if target_region["width"] == region["width"]:
            if dy < 2:
                return None
            return [(candidate[:1], 100, 80), (candidate[1:], 100, 120)]
        return [(candidate[:1], 100, 70), (candidate[1:], 100, 130)]

    monkeypatch.setattr("bwpdiy.render.text._layout_at_size", fake_layout)
    monkeypatch.setattr(
        "bwpdiy.render.text._vertical_padding_delta",
        lambda lines, font, region, *args: 10 if region["width"] == 200 else 0)
    fitted = _fit(parse_items("甲乙"), region, lib, {0: ((0, 0),)}, text_layout="smart")
    assert fitted is not None
    assert [cy for _, _, cy in fitted[1]] == [80, 120]
