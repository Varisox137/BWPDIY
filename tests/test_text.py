import math

from PIL import Image, ImageChops, ImageFilter
import pytest

from bwpdiy.render.assets import AssetLibrary
from bwpdiy.render.text import TEXT_FILL, draw_region, fit_in_region


def test_semantic_tokenizer_includes_shikigami_and_domain_words():
    from bwpdiy.render.semantic import tokenize_text
    assert tokenize_text("独眼小僧受到敌方式神的战斗伤害") == [
        "独眼小僧", "受到", "敌方", "式神", "的", "战斗", "伤害",
    ]
    assert tokenize_text("幽魂形态出击")[0] == "幽魂形态"
    assert "派系" in tokenize_text("改变一个式神派系直到其气绝")


def test_semantic_tokenizer_keeps_numbers_and_classifiers_whole():
    from bwpdiy.render.semantic import DEFAULT_LEXICON, tokenize_text
    assert tokenize_text("20点伤害，三次出击，2名式神与两名式神，一回合10点") == [
        "20点", "伤害", "，", "三次", "出击", "，", "2名", "式神", "与",
        "两名", "式神", "，", "一回合", "10点",
    ]
    assert tokenize_text("20/10") == ["20", "/", "10"]
    assert tokenize_text("二十点") == ["二十点"]
    for classifier in ("种", "个", "名", "点", "次", "位", "张", "项"):
        assert tokenize_text(f"2{classifier}") == [f"2{classifier}"]

    def chars(text):
        return [("char", char, False) for char in text]

    for left, right in (("造成2", "0点伤害"), ("造成20", "点伤害"),
                        ("三次攻击和20回", "合造成伤害")):
        assert DEFAULT_LEXICON.count_line_splits([chars(left), chars(right)]) == 1
    assert DEFAULT_LEXICON.count_line_splits([chars("造成20点"), chars("伤害")]) == 0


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




def test_wrap_rejects_carried_group_too_wide_for_new_line(assets_dir):
    from bwpdiy.render.text import _layout_at_size, _line_width, parse_items
    lib = AssetLibrary(assets_dir)
    font = lib.font("desc", 36)
    region = rect_region(0, 0, 40, 200)
    assert (_line_width(parse_items("i甲"), font, {}) <= 40
            < _line_width(parse_items("甲，"), font, {}))
    assert _layout_at_size(parse_items("i甲，"), font, region, True, lib=lib) is None


def test_smart_narrowing_skips_when_shortest_line_is_half_longest(assets_dir):
    """末行已达到最长行一半时保留默认宽度，不再为绝对均衡继续缩窄。"""
    lib = AssetLibrary(assets_dir)
    font36 = lib.font("desc", 36)
    region = rect_region(100, 100, 100 + math.ceil(font36.getlength("甲乙丙丁戊己")) + 1,
                         300, font_range=[36, 36])
    original_width = region["width"]
    font, lines = fit_in_region("甲乙丙丁戊己庚辛壬", region, lib, text_layout="smart")
    assert font.size == 36
    assert [line for line, _, _ in lines] == ["甲乙丙丁戊己", "庚辛壬"]
    assert region["width"] == original_width


def test_smart_narrowing_stops_when_shortest_line_reaches_half_longest(assets_dir):
    """末行过短时仅缩到最短行达到最长行的一半，不继续追求等长。"""
    lib = AssetLibrary(assets_dir)
    font36 = lib.font("desc", 36)
    region = rect_region(100, 100, 100 + math.ceil(font36.getlength("甲乙丙丁戊己庚辛")) + 1,
                         300, font_range=[36, 36])
    font, lines = fit_in_region("甲乙丙丁戊己庚辛壬癸", region, lib, text_layout="smart")
    assert font.size == 36
    assert [line for line, _, _ in lines] == ["甲乙丙丁戊己", "庚辛壬癸"]


def test_smart_narrowing_only_changes_penultimate_line(assets_dir):
    """仅缩短倒数第二行并扩充末行，前面的行保持最大填充结果。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(100, 100, 350, 225, font_range=[24, 24])
    text = "[[增强]]：你每有一个气绝的式神，此牌便获得1#ll。"
    font, lines = fit_in_region(text, region, lib, text_layout="smart")
    assert font.size == 24
    assert [line for line, _, _ in lines] == [
        "增强：你每有一个气绝", "的式神，此牌便", "获得1。",
    ]


def test_last_line_balancing_keeps_round_end_phrase(assets_dir):
    lib = AssetLibrary(assets_dir)
    region = rect_region(100, 100, 350, 225, font_range=[24, 24])
    fitted = fit_in_region("每个回合结束时，恢复全部#sm。", region, lib)
    assert fitted is not None
    assert fitted[0].size == 24
    assert [line for line, _, _ in fitted[1]] == [
        "每个回合结束时，", "恢复全部。",
    ]










def test_smart_wrap_keeps_highlight_on_one_line_without_extra_line(assets_dir):
    lib = AssetLibrary(assets_dir)
    font36 = lib.font("desc", 36)
    region = rect_region(0, 0, math.ceil(font36.getlength("甲乙丙")) + 9, 200,
                         font_range=[36, 36])
    font, lines = fit_in_region("甲乙[[丙丁]]戊", region, lib, text_layout="smart")
    assert font.size == 36
    assert [text for text, _, _ in lines] == ["甲乙", "丙丁戊"]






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


def test_obstacle_only_collides_with_actual_text_pixels(assets_dir):
    """角标落在行高空白而非字形墨迹上时，不按行矩形误判遮挡或降低字号。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(100, 100, 300, 200, wrap=False, font_range=[36, 36])
    mask = ink_mask([(120, 128, 280, 132)])
    fitted = fit_in_region("一", region, lib, obstacle_mask=mask)
    assert fitted is not None
    assert fitted[0].size == 36
    assert fitted[1][0][1] == 200
    image = draw_region(canvas(), lib, "一", region, obstacle_mask=mask)
    assert ImageChops.multiply(image.getchannel("A"), mask).getbbox() is None


def test_fit_wraps_and_shrinks(assets_dir):
    lib = AssetLibrary(assets_dir)
    long = "这是一段非常非常长的描述文本需要换行并且缩小字号才能排下" * 3
    font, lines = fit_in_region(long, rect_region(100, 100, 300, 300), lib)
    assert len(lines) > 1 and font.size < 36




def test_draw_region_renders_pixels(assets_dir):
    lib = AssetLibrary(assets_dir)
    img = draw_region(canvas(), lib, "渲染测试", rect_region(100, 100, 400, 200))
    assert sum(1 for p in img.get_flattened_data() if p[3] > 0) > 50


def test_obstacles_sealing_line_returns_none(assets_dir):
    # 双侧墨迹封死中间行带：fit 返回 None，draw 安全兜底不抛异常也不绘制重叠文本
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







def test_text_and_obstacle_actual_pixels_do_not_overlap(assets_dir):
    """最终描述与角标的实际非透明像素不得相交，不再额外强制横向间距。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(100, 300, 400, 380)
    mask = ink_mask([(100, 320, 200, 380)])
    text = "描述文本避让验证需要足够长度填满收窄后的行宽。" * 2
    img = draw_region(canvas(), lib, text, region, obstacle_mask=mask)
    assert ImageChops.multiply(img.getchannel("A"), mask).getbbox() is None


# ---------- 竖直居中 ----------



def test_vertical_center_multiline(assets_dir):
    lib = AssetLibrary(assets_dir)
    text = "这是一段非常非常长的描述文本需要换行并且缩小字号才能排下" * 3
    font, lines = fit_in_region(text, rect_region(100, 100, 300, 300), lib)
    assert len(lines) > 1
    assert abs((lines[0][2] + lines[-1][2]) / 2 - 200) <= 1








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
    ink = lambda img: sum(1 for p in img.get_flattened_data() if p[3] > 0)
    plain = draw_region(canvas(), lib, "测试图标", region)
    with_icon = draw_region(canvas(), lib, "测试#ll图标", region)
    assert ink(with_icon) > ink(plain)
    font, lines = fit_in_region("测试#ll图标", region, lib)
    assert lines[0][0] == "测试图标"  # 行纯文本不含图标记号






def test_inline_faction_icons_crop_nontransparent_pixels_and_pad_square(assets_dir):
    from bwpdiy.render.text import _icon_image
    lib = AssetLibrary(assets_dir)
    for style in (1, 2, 3):
        icon = _icon_image("hl", lib, "black", style)
        source = lib.icon(f"faction_red_{style}")
        cropped = source.crop(source.getchannel("A").getbbox())
        side = max(cropped.size)
        expected = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        expected.alpha_composite(cropped, ((side - cropped.width) // 2, (side - cropped.height) // 2))
        assert icon.size == expected.size
        assert icon.tobytes() == expected.tobytes()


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
            "shikigami": "山风", "description": "#hl"}
    render_card(card, assets_dir)
    render_card(dict(card, inline_faction_style=3), assets_dir)
    assert "faction_red_1" in calls
    assert "faction_red_3" in calls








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
    assert smart is not None
    assert smart[0].size == 24
    assert len(smart[1]) == 2




def test_smart_dp_does_not_balance_line_widths(assets_dir, monkeypatch):
    """行数、语义与断行罚项相同时，保留每行尽量填满的贪心结果。"""
    from bwpdiy.render.text import _wrap_paragraph_dp, parse_items
    lib = AssetLibrary(assets_dir)
    font = lib.font("desc", 24)
    items = parse_items("甲乙丙丁")
    widths = {"甲": 6, "乙": 4, "丙": 2, "丁": 2}
    monkeypatch.setattr(
        "bwpdiy.render.text._line_width",
        lambda line, font, icon_w: sum(widths[value] for _, value, _ in line),
    )
    start_y, lh, capacities = 5, 10, (10, 9, 12)
    span_at = lambda y: (0, capacities[round((y - start_y) / lh)])
    lines = _wrap_paragraph_dp(items, start_y, span_at, lh, 35, font, {})
    assert lines is not None
    assert [[value for _, value, _ in line] for line in lines] == [
        ["甲", "乙"], ["丙", "丁"],
    ]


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


def test_semantic_line_break_prefers_complete_words(assets_dir, monkeypatch):
    """同字号同行数且不遮挡时，避免拆开“敌方/式神”等领域词。"""
    import json
    from pathlib import Path
    from bwpdiy.render import pipeline
    from bwpdiy.render.layout import get_type_layout
    text = "当独眼小僧受到敌方式神的战斗伤害时，[[投射]]：造成2点伤害。"
    card = {"type": "式神", "name": "独眼小僧", "description": text,
            "shikigami": "独眼小僧", "faction": "紫岩", "power": 0, "health": 6}
    lib = AssetLibrary(assets_dir)
    layouts = json.loads(Path(
        "bwpdiy/render/default_layout.json").read_text(encoding="utf-8"))
    layout = get_type_layout(layouts, "式神", "black")
    frame_info = {}
    pipeline._normalize_frame(lib.frame("form", "black"), frame_info)
    layout = pipeline._to_canvas_coords(layout, *frame_info["anchor"])
    captured = {}

    def capture(canvas, lib, text, region, **kwargs):
        captured.update(region=region, kwargs=kwargs)
        return canvas

    monkeypatch.setattr(pipeline, "draw_region", capture)
    pipeline._draw_static(
        Image.new("RGBA", (512, 512), (0, 0, 0, 0)), layout, card, lib, "black")
    kwargs = captured["kwargs"]
    fitted = fit_in_region(
        text, captured["region"], lib, obstacle_mask=kwargs["obstacle_mask"],
        icon_variant=kwargs["icon_variant"], text_layout="smart")
    assert fitted is not None
    assert fitted[0].size == 24
    assert [line[0] for line in fitted[1]] == [
        "当独眼小僧受到敌方", "式神的战斗伤害时，", "投射：造成2点伤害。",
    ]
    region = captured["region"]
    anchor_x = region["center"][0] + region.get("center_offset", [0, 0])[0]
    assert all(cx == pytest.approx(anchor_x) for _, cx, _ in fitted[1])


def test_smart_dp_prioritizes_earlier_unbroken_line_width(assets_dir):
    """自欺应先填满不拆词的首行；新生双面不能为填满首行而拆开派系。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(0, 0, 246, 300, font_range=[24, 24])
    fitted = fit_in_region(
        "对一个式神造成X点伤害，X为场上未气绝式神的所属派系数量总和的2倍。",
        region, lib, text_layout="smart")
    assert fitted is not None
    assert fitted[0].size == 24
    assert len(fitted[1]) == 4
    assert fitted[1][0][0] == "对一个式神造成X点"

    fitted = fit_in_region(
        "[[瞬发]]。使一个式神变为任一派系，抽一张牌。",
        region, lib, text_layout="smart")
    assert fitted is not None
    plain_lines = [line[0] for line in fitted[1]]
    assert not any(left.endswith("派") and right.startswith("系")
                   for left, right in zip(plain_lines, plain_lines[1:]))


def test_adjacent_line_balancing_can_extend_earlier_line(assets_dir, monkeypatch):
    """首行过短时把下一行开头移回，不局限于末两行的单向调整。"""
    import json
    from pathlib import Path
    from bwpdiy.render import pipeline
    from bwpdiy.render.layout import get_type_layout
    text = "当九命猫气绝时，复活她并结附一个‘[[九命]]’。"
    card = {"type": "式神", "name": "九命猫", "description": text,
            "shikigami": "九命猫", "faction": "红莲", "power": 3, "health": 2}
    lib = AssetLibrary(assets_dir)
    layouts = json.loads(Path(
        "bwpdiy/render/default_layout.json").read_text(encoding="utf-8"))
    layout = get_type_layout(layouts, "式神", "black")
    frame_info = {}
    pipeline._normalize_frame(lib.frame("form", "black"), frame_info)
    layout = pipeline._to_canvas_coords(layout, *frame_info["anchor"])
    captured = {}

    def capture(canvas, lib, text, region, **kwargs):
        captured.update(region=region, kwargs=kwargs)
        return canvas

    monkeypatch.setattr(pipeline, "draw_region", capture)
    pipeline._draw_static(
        Image.new("RGBA", (512, 512), (0, 0, 0, 0)), layout, card, lib, "black")
    kwargs = captured["kwargs"]
    fitted = fit_in_region(
        text, captured["region"], lib, obstacle_mask=kwargs["obstacle_mask"],
        icon_variant=kwargs["icon_variant"], text_layout="smart")
    assert fitted is not None
    assert fitted[0].size == 24
    assert [line[0] for line in fitted[1]] == [
        "当九命猫气绝时，", "复活她并结附", "一个‘九命’。",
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
    assert len(fitted[1]) == 5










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




def test_text_layout_wrap_is_legacy_smart_alias(assets_dir):
    """旧 wrap 数据仍可读，但排版行为与智能模式一致。"""
    lib = AssetLibrary(assets_dir)
    region = rect_region(100, 100, 400, 300)
    text = "贯通，连击。随后造成2点伤害。"
    smart = fit_in_region(text, region, lib, text_layout="smart")
    wrap = fit_in_region(text, region, lib, text_layout="wrap")
    assert wrap == smart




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


def test_smart_manual_break_keeps_every_line_centered(assets_dir, monkeypatch):
    """下角标存在时也要求所有行居中，不再用水平平移保留字号或行数。"""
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
    assert all(cx == pytest.approx(256) for _, cx, _ in fitted[1])


def test_highlight_does_not_reduce_font_with_corner_obstacles(assets_dir, monkeypatch):
    """高亮可参与防拆词，但不应因此降低字号或增加行数。"""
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
    assert len(plain[1]) == len(marked[1]) == 4
    anchor_x = captured["region"]["center"][0]
    assert all(cx == pytest.approx(anchor_x) for _, cx, _ in plain[1] + marked[1])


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
