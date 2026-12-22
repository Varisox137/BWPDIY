from PIL import Image

import pytest

from bwpdiy.render.assets import AssetLibrary
from bwpdiy.render.badges import STAT_COLORS, render_element


def canvas():
    return Image.new("RGBA", (512, 512), (0, 0, 0, 0))


def opaque(img):
    return sum(1 for p in img.get_flattened_data() if p[3] > 0)


def test_level_badge(assets_dir):
    lib = AssetLibrary(assets_dir)
    elem = {"kind": "level_badge", "pos": [120, 65], "base_size": 72, "star_size": 60, "num_size": 40}
    img = render_element(canvas(), lib, "level", elem, {"level": 2, "evolve": True})
    assert img.getpixel((120, 65))[3] > 0
    # 无 level 字段：跳过
    assert render_element(canvas(), lib, "level", elem, {}) == canvas() or \
        opaque(render_element(canvas(), lib, "level", elem, {})) == 0






def _flank_elem():
    return {"kind": "rarity_flank", "pos": [256, 358], "gap": 32, "size": 24, "margin": 8}




def test_rarity_flank_long_name_moves(assets_dir):
    """长名（name_width/2+margin > gap）双标按与卡名缘固定 margin 外移。"""
    lib = AssetLibrary(assets_dir)
    elem = _flank_elem()
    # 120/2+8=68 > 32：右标中心 x=256+68(+1)
    wide = render_element(canvas(), lib, "rarity", elem, {"rarity": "SSR"}, {"name_width": 120})
    assert wide.getpixel((256 + 68, 358))[3] > 0
    assert wide.getpixel((256 + 68 + 24, 358))[3] == 0
    short = render_element(canvas(), lib, "rarity", elem, {"rarity": "SSR"}, {"name_width": 0})
    assert short.getpixel((256 + 68, 358))[3] == 0




def test_faction(assets_dir):
    lib = AssetLibrary(assets_dir)
    img = render_element(canvas(), lib, "faction",
                         {"kind": "faction", "pos": [256, 318], "size": 44}, {"faction": "红莲"})
    assert opaque(img) > 0
    # 无相：跳过
    assert opaque(render_element(canvas(), lib, "faction",
                                 {"kind": "faction", "pos": [256, 318], "size": 44},
                                 {"faction": "无相"})) == 0


def test_faction_style(assets_dir):
    """卡面 faction_style（1-3）覆盖布局元素 style（缺省 2）：三样式渲染互不相同。"""
    lib = AssetLibrary(assets_dir)
    elem = {"kind": "faction", "pos": [256, 318], "size": 44, "style": 2}
    imgs = [render_element(canvas(), lib, "faction", elem,
                           {"faction": "红莲", "faction_style": s}) for s in (1, 2, 3)]
    for img in imgs:
        assert opaque(img) > 0
    assert list(imgs[0].get_flattened_data()) != list(imgs[1].get_flattened_data())
    assert list(imgs[1].get_flattened_data()) != list(imgs[2].get_flattened_data())
    # 缺省 faction_style = 布局 style（2）
    assert list(imgs[1].get_flattened_data()) == list(render_element(
        canvas(), lib, "faction", elem, {"faction": "红莲"}).get_flattened_data())


def test_bitmap_digits_use_assets_scale_and_ink_gap(assets_dir):
    from bwpdiy.render.badges import _render_digits

    lib = AssetLibrary(assets_dir)
    one = _render_digits("1", lib, 64, "white")
    bbox = lib.number("white", "1").getchannel("A").getbbox()
    assert one.size == (bbox[2] - bbox[0], bbox[3] - bbox[1])
    yellow = _render_digits("1", lib, 64, "yellow")
    orange = _render_digits("1", lib, 64, "orange")
    assert yellow.tobytes() == orange.tobytes()
    four = _render_digits("4", lib, 64, "white")
    pair = _render_digits("41", lib, 64, "white")
    assert pair.height == four.height and pair.width > one.width


def test_stat_digit_spacing(assets_dir):
    """最小墨迹间距随字号线性变化（字号/20），数字竖直中点仍对齐。"""
    from bwpdiy.render.badges import _render_digits, _row_ink_extents
    lib = AssetLibrary(assets_dir)
    one = _render_digits("1", lib, 40)
    four = _render_digits("4", lib, 40)
    pair = _render_digits("41", lib, 40)
    expected_gap = 40 / 20
    assert pair.width < four.width + one.width + expected_gap
    two = _render_digits("2", lib, 40)
    pair2 = _render_digits("22", lib, 40)
    h2 = pair2.height
    x1 = pair2.width - two.width
    off1 = (h2 - two.height) // 2
    extL = _row_ink_extents(pair2.crop((0, 0, x1, h2)))
    extR = _row_ink_extents(pair2.crop((x1, 0, pair2.width, h2)))
    dists = [x1 + extR[y - off1][0] - extL[y][1]
             for y in range(h2)
             if 0 <= y - off1 < two.height and extL[y] and extR[y - off1]]
    assert min(dists) == expected_gap
    pair11 = _render_digits("11", lib, 40)
    x1 = pair11.width - one.width
    rowsL = [y for y, e in enumerate(_row_ink_extents(pair11.crop((0, 0, x1, pair11.height)))) if e]
    rowsR = [y for y, e in enumerate(_row_ink_extents(pair11.crop((x1, 0, pair11.width, pair11.height)))) if e]
    assert rowsL == rowsR


@pytest.mark.parametrize("color", ["white", "red", "green", "purple", "yellow"])
def test_bitmap_digit_colors_come_from_assets(assets_dir, color):
    from bwpdiy.render.badges import _render_digits

    lib = AssetLibrary(assets_dir)
    file_color = "orange" if color == "yellow" else color
    source = lib.number(file_color, "6")
    expected = source.crop(source.getchannel("A").getbbox())
    actual = _render_digits("6", lib, 64, color)
    assert actual.size == expected.size
    assert actual.tobytes() == expected.tobytes()




def test_bitmap_infinity_uses_white_inf_asset(assets_dir):
    from bwpdiy.render.badges import _render_infinity

    lib = AssetLibrary(assets_dir)
    for font_size, expected_size in ((64, (46, 25)), (128, (96, 60))):
        source = lib.number("white", "inf")
        source = source.resize((source.width * font_size // 64, font_size),
                               Image.Resampling.LANCZOS)
        expected = source.crop(source.getchannel("A").getbbox())
        actual = _render_infinity(lib, font_size)
        assert actual.size == expected_size == expected.size
        assert actual.getchannel("A").getbbox() is not None
        assert actual.tobytes() == expected.tobytes()


@pytest.mark.parametrize("color,name,size", [
    ("orange", "minus", (21, 64)),
    ("purple", "plus", (27, 64)),
    ("purple", "minus", (21, 64)),
])
def test_bitmap_sign_assets_and_rendering(assets_dir, color, name, size):
    from bwpdiy.render.badges import _render_sign

    lib = AssetLibrary(assets_dir)
    source = lib.number(color, name)
    assert source.size == size
    bbox = source.getchannel("A").getbbox()
    assert bbox is not None
    cropped = source.crop(bbox)
    scale = min(32 / cropped.width, 32 / cropped.height)
    expected = cropped.resize((round(cropped.width * scale), round(cropped.height * scale)),
                              Image.Resampling.LANCZOS)
    actual = _render_sign(lib, name, 32, color)
    assert actual.size == expected.size
    assert actual.getchannel("A").getbbox() is not None
    assert actual.tobytes() == expected.tobytes()


@pytest.mark.parametrize("color,name,size", [
    ("orange", "minus", (21, 64)),
    ("purple", "plus", (27, 64)),
    ("purple", "minus", (21, 64)),
])
def test_synthesized_signs_use_calibrated_digit_gradient(assets_dir, color, name, size):
    from bwpdiy.render.badges import _tint

    lib = AssetLibrary(assets_dir)
    source = lib.number("white", name)
    if source.size != size:
        padded = Image.new("RGBA", size)
        padded.alpha_composite(source, ((size[0] - source.width) // 2,
                                        (size[1] - source.height) // 2))
        source = padded
    endpoint_color = "yellow" if color == "orange" else color
    expected = _tint(source, *STAT_COLORS[endpoint_color])
    actual = lib.number(color, name)
    assert actual.tobytes() == expected.tobytes()


def test_bitmap_sign_yellow_uses_orange_asset(assets_dir):
    from bwpdiy.render.badges import _render_sign

    lib = AssetLibrary(assets_dir)
    assert (_render_sign(lib, "plus", 32, "yellow").tobytes()
            == _render_sign(lib, "plus", 32, "orange").tobytes())


@pytest.mark.parametrize("color", ["red", "green", "purple"])
def test_stat_value_colors(assets_dir, color):
    """数值变色（<field>_color）：与默认白字渲染不同；带符号时符号同步变色。"""
    lib = AssetLibrary(assets_dir)
    elem = {"kind": "stat", "field": "power+", "pos": [160, 485],
            "icon_size": 32, "num_offset": [22, 0], "font_size": 30}
    white = render_element(canvas(), lib, "power", elem, {"type": "战斗", "power+": 2})
    colored = render_element(canvas(), lib, "power", elem,
                             {"type": "战斗", "power+": 2, "power+_color": color})
    assert list(white.get_flattened_data()) != list(colored.get_flattened_data())
    top, _ = STAT_COLORS[color]
    # 变色数字墨迹中出现目标色系像素（渐变顶色附近）
    found = any(abs(r - top[0]) < 40 and abs(g - top[1]) < 40 and abs(b - top[2]) < 40
                for r, g, b, a in colored.get_flattened_data() if a > 200)
    assert found


@pytest.mark.parametrize("color", ["yellow", "cyan", "purple", "red", "blue", "brown"])
def test_level_badge_colors(assets_dir, color):
    """勾玉六色素材齐备可渲染；非黄色与黄色渲染结果不同。"""
    lib = AssetLibrary(assets_dir)
    elem = {"kind": "level_badge", "pos": [120, 65], "base_size": 72, "num_size": 40}
    img = render_element(canvas(), lib, "level", elem, {"level": 2, "level_color": color})
    assert opaque(img) > 0
    if color != "yellow":
        yellow = render_element(canvas(), lib, "level", elem, {"level": 2})
        assert list(img.get_flattened_data()) != list(yellow.get_flattened_data())


def test_stat_signed_and_offset(assets_dir):
    lib = AssetLibrary(assets_dir)
    elem = {"kind": "stat", "field": "power+", "pos": [160, 485],
            "icon_size": 32, "num_offset": [22, 0], "font_size": 30}
    img = render_element(canvas(), lib, "power", elem, {"type": "战斗", "power+": 1})
    assert opaque(img) > 100  # 图标+符号+数字像素
    # 缺字段跳过
    assert opaque(render_element(canvas(), lib, "power", elem, {"type": "战斗"})) == 0


@pytest.mark.parametrize("card, field", [
    ({"type": "式神", "power": 10 ** 10}, "power"),
    ({"type": "形态", "health": 10 ** 10}, "health"),
    ({"type": "幻境", "durability": 10 ** 10}, "durability"),
    ({"type": "战斗", "power+": 10 ** 10}, "power+"),
    ({"type": "战斗", "shield+": -(10 ** 10)}, "shield+"),
    ({"type": "法术", "evolve": True, "health+": 10 ** 10}, "health+"),
])
def test_stat_accepts_ten_digits_and_rejects_eleven(assets_dir, card, field):
    lib = AssetLibrary(assets_dir)
    elem = {"kind": "stat", "field": field, "pos": [160, 485],
            "icon_size": 32, "num_offset": [22, 0], "font_size": 30}
    maximum = 10 ** 10 - 1
    valid = dict(card)
    valid[field] = maximum if card[field] >= 0 else -maximum
    assert opaque(render_element(canvas(), lib, field, elem, valid)) > 0
    with pytest.raises(ValueError, match="10 位"):
        render_element(canvas(), lib, field, elem, card)


@pytest.mark.parametrize("value, sign", [(10, "plus"), (-10, "minus")])
def test_burst_signed_white_component(assets_dir, sign, value):
    lib = AssetLibrary(assets_dir)
    elem = {"kind": "burst", "_anchor": [100, 60], "offset": [0, 50],
            "icon_size": 50, "num_offset": [0, 0], "font_size": 36,
            "stroke_width": 2, "sign_size_plus": 20, "sign_size_minus": 14,
            "sign_offset": [0, 0], "group_offset": [0, 0]}
    card = {"type": "法术", "burst": value}
    img = render_element(canvas(), lib, "burst", elem, card)
    assert opaque(img) > 0
    assert opaque(render_element(canvas(), lib, "burst", elem,
                                 {"type": "法术", "burst": 0})) == 0
    assert img.tobytes() == render_element(
        canvas(), lib, "burst", elem, dict(card, burst_color="red")).tobytes()
    for card_type in ("式神", "协战"):
        assert opaque(render_element(canvas(), lib, "burst", elem,
                                     {"type": card_type, "burst": value})) == 0




def test_text_element_centered(assets_dir):
    """kind=text 点元素：以 pos 为中心水平居中单行文本；字段缺失跳过。"""
    lib = AssetLibrary(assets_dir)
    elem = {"kind": "text", "pos": [256, 358], "font_size": 30, "font": "name"}
    img = render_element(canvas(), lib, "name", elem, {"name": "测试卡名"})
    bbox = img.getchannel("A").getbbox()
    assert bbox
    cx = (bbox[0] + bbox[2]) / 2
    assert abs(cx - 256) <= 1  # 水平居中于 pos
    cy = (bbox[1] + bbox[3]) / 2
    assert abs(cy - 358) < elem["font_size"] / 2  # 竖直在 pos 附近（mm 锚点按字体度量居中）
    # 字段缺失/为空：原样返回
    assert opaque(render_element(canvas(), lib, "footer", elem, {})) == 0


def _band_bbox(img, x0, x1, y0=460, y1=510):
    """条带内不透明像素的整体 bbox（原图坐标）；无墨迹返回 None。"""
    region = img.crop((x0, y0, x1, y1))
    bbox = region.getchannel("A").point(lambda v: 255 if v > 10 else 0).getbbox()
    if bbox is None:
        return None
    return (bbox[0] + x0, bbox[1] + y0, bbox[2] + x0, bbox[3] + y0)


def _cy(bbox):
    return (bbox[1] + bbox[3]) / 2










@pytest.mark.parametrize("card", [
    {"type": "法术", "power+": 3},                # 非觉醒法术：无任何角标
    {"type": "法术", "evolve": False, "power+": 3},
    {"type": "协战", "power+": 3},                # 协战：无 stat
    {"type": "式神", "power+": 3},                # 表外 (type, field) 组合
    {"type": "形态", "shield+": 2},               # 表外：形态无护甲加成
    {"power+": 3},                                # 缺 type
])
def test_stat_matrix_off_whitelist_skipped(assets_dir, card):
    """适用矩阵表外组合即使 card 带该字段也不绘制。"""
    lib = AssetLibrary(assets_dir)
    field = "shield+" if "shield+" in card else "power+"
    elem = {"kind": "stat", "field": field, "pos": [160, 485],
            "icon_size": 32, "num_offset": [22, 0], "font_size": 30}
    assert opaque(render_element(canvas(), lib, "stat", elem, card)) == 0






def test_stat_rendered_helper():
    """stat_rendered：stat 元素实际渲染判定（渲染与文本避让障碍同口径），按适用矩阵。"""
    from bwpdiy.render.badges import stat_rendered
    shield = {"kind": "stat", "field": "shield+"}
    assert stat_rendered(shield, {"type": "战斗", "shield+": 2})
    assert stat_rendered(shield, {"type": "战斗", "shield+": -1})
    assert not stat_rendered(shield, {"type": "战斗", "shield+": 0})
    assert not stat_rendered(shield, {"type": "战斗"})  # 字段缺失
    durability = {"kind": "stat", "field": "durability"}
    assert stat_rendered(durability, {"type": "幻境", "durability": 0})  # 幻境 0 照渲
    power = {"kind": "stat", "field": "power+"}
    assert stat_rendered(power, {"type": "法术", "evolve": True, "power+": 3})  # 法术觉醒
    assert not stat_rendered(power, {"type": "法术", "evolve": True, "power+": 0})  # 觉醒 0 不绘
    assert not stat_rendered(power, {"type": "法术", "power+": 3})  # 非觉醒法术不绘
    assert not stat_rendered(power, {"type": "协战", "power+": 3})  # 协战无 stat
    assert not stat_rendered(power, {"type": "式神", "power+": 3})  # 表外组合
    body = {"kind": "stat", "field": "power"}
    assert stat_rendered(body, {"type": "式神", "power": 0})  # 式神 0 照渲




def test_stat_negative_shield_uses_fragile_badge(assets_dir):
    """战斗护甲按当前值自动选贴图：值 < 0 用破甲（combat_fragile_2），否则护甲。"""
    lib = AssetLibrary(assets_dir)
    elem = {"kind": "stat", "field": "shield+", "pos": [360, 485],
            "icon_size": 32, "num_offset": [40, 0], "font_size": 30}  # 数字远移，图标区纯净
    pos_img = render_element(canvas(), lib, "shield", elem, {"type": "战斗", "shield+": 1})
    neg_img = render_element(canvas(), lib, "shield", elem, {"type": "战斗", "shield+": -1})
    assert list(pos_img.get_flattened_data()) != list(neg_img.get_flattened_data())  # 负值换用破甲贴图
    # 负值图标区与 fragile_2 贴图直贴一致（钉死负值贴图来源）
    from bwpdiy.render.badges import FRAGILE_VARIANT, _paste_element
    direct = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    direct = _paste_element(direct, lib.stat_badge(f"combat_fragile_{FRAGILE_VARIANT}"),
                            (360, 485), (32, 32))
    icon_box = (344, 469, 376, 501)
    assert (neg_img.crop(icon_box).tobytes() == direct.crop(icon_box).tobytes())




def test_stat_fragile_variant_selectable(assets_dir):
    """破甲贴图变体可配：fragile_variant=1 用 combat_fragile_1，缺省为 2。"""
    from bwpdiy.render.badges import FRAGILE_VARIANT, _paste_element
    lib = AssetLibrary(assets_dir)
    elem = {"kind": "stat", "field": "shield+", "pos": [360, 485],
            "icon_size": 32, "num_offset": [40, 0], "font_size": 30}
    card = {"type": "战斗", "shield+": -1}
    v1 = render_element(canvas(), lib, "shield", dict(elem, fragile_variant=1), card)
    direct = _paste_element(Image.new("RGBA", (512, 512), (0, 0, 0, 0)),
                            lib.stat_badge("combat_fragile_1"), (360, 485), (32, 32))
    icon_box = (344, 469, 376, 501)
    assert v1.crop(icon_box).tobytes() == direct.crop(icon_box).tobytes()
    default = render_element(canvas(), lib, "shield", elem, card)
    direct2 = _paste_element(Image.new("RGBA", (512, 512), (0, 0, 0, 0)),
                             lib.stat_badge(f"combat_fragile_{FRAGILE_VARIANT}"),
                             (360, 485), (32, 32))
    assert default.crop(icon_box).tobytes() == direct2.crop(icon_box).tobytes()
    assert list(v1.get_flattened_data()) != list(default.get_flattened_data())  # 两变体视觉不同


def test_stat_part_split(assets_dir):
    """stat 分层绘制：icon 层只画角标图标、number 层只画符号+数字，
    两层顺序叠加与完整渲染逐像素一致（pipeline 描述文本后压数值层的依据）。"""
    lib = AssetLibrary(assets_dir)
    elem = {"kind": "stat", "field": "power+", "pos": [160, 485],
            "icon_size": 32, "num_offset": [22, 0], "font_size": 30}
    card = {"type": "战斗", "power+": -2}
    full = render_element(canvas(), lib, "power", elem, card)
    icon_only = render_element(canvas(), lib, "power", elem, card, stat_part="icon")
    number_only = render_element(canvas(), lib, "power", elem, card, stat_part="number")
    layered = render_element(icon_only, lib, "power", elem, card, stat_part="number")
    assert layered.tobytes() == full.tobytes()
    # number 层不带图标：图标中心（160,485）在 number_only 上无墨迹，full 上有
    assert number_only.getchannel("A").getpixel((160, 485)) == 0
    assert full.getchannel("A").getpixel((160, 485)) > 0


# ---------- 掩膜采集：composite 贴图保真（P1 修复） ----------

def test_paste_centered_composite_preserves_alpha():
    """composite=True 走 alpha_composite：透明层上源 alpha 保真（默认 paste 会平方 alpha）。"""
    from bwpdiy.render.common import paste_centered
    src = Image.new("RGBA", (4, 4), (10, 10, 10, 20))  # 淡边缘 alpha=20
    out = paste_centered(canvas(), src, (100, 100), composite=True)
    assert out.getchannel("A").getpixel((100, 100)) == 20  # 保真入掩膜（>10）
    default = paste_centered(canvas(), src, (100, 100))
    assert default.getchannel("A").getpixel((100, 100)) < 10  # 默认 paste：20²/255≈1 被掩膜丢弃


def test_stat_mask_composite_covers_faint_edges(assets_dir):
    """淡边缘图标：composite 掩膜严格覆盖默认 paste 掩膜，且吃到 alpha≤50 的淡边缘。"""
    from types import SimpleNamespace

    from bwpdiy.render.geometry import mask_row_runs
    lib = AssetLibrary(assets_dir)
    # 合成淡边缘图标：中心实、外圈 alpha=20（实卡有 ~8% 可见度，默认 paste 平方后被 alpha_min=10 丢弃）
    icon = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    from PIL import ImageDraw
    d = ImageDraw.Draw(icon)
    d.rectangle((8, 8, 23, 23), fill=(10, 10, 10, 255))
    d.rectangle((4, 4, 27, 27), outline=(10, 10, 10, 20), width=4)
    fake_lib = SimpleNamespace(stat_badge=lambda *a, **k: icon, number=lib.number)
    elem = {"kind": "stat", "field": "power",
            "pos": [100, 100], "icon_size": 32, "num_offset": [60, 0], "font_size": 30}
    card = {"type": "式神", "power": 3}
    default_runs = mask_row_runs(render_element(canvas(), fake_lib, "power", elem, card)
                                 .getchannel("A"))
    composite_runs = mask_row_runs(render_element(canvas(), fake_lib, "power", elem, card,
                                                  composite=True).getchannel("A"))
    # 图标行 y=100：默认掩膜左界在实芯 x≈92，composite 掩膜吃到淡边缘 x≈88（严格更宽）
    default_left = min(x0 for x0, _ in default_runs[100])
    composite_left = min(x0 for x0, _ in composite_runs[100])
    assert composite_left < default_left
    # 超集关系：默认掩膜的每个墨迹区间都被 composite 掩膜覆盖
    for row, runs in default_runs.items():
        for x0, x1 in runs:
            assert any(c0 <= x0 and x1 <= c1 for c0, c1 in composite_runs[row])


# ---------- 协战双式神框（duo_frame） ----------

def _duo_elem():
    return {"kind": "duo_frame", "pos": [91, 164], "size": [74, 147]}


def _duo_slot(art, faction="苍叶"):
    return {"art": {"path": str(art), "offset_x": 0, "offset_y": 0, "scale": 1.0, "rotate": 0},
            "faction": faction}




def test_duo_frame_empty_slots_fallback(assets_dir):
    """开启但无 _duo（或槽位 None）：只画底板+双框（空菱形），不报错。"""
    lib = AssetLibrary(assets_dir)
    card = {"type": "协战", "duo_frame": True}
    a = render_element(canvas(), lib, "duo_frame", _duo_elem(), card)
    assert opaque(a) > 0
    b = render_element(canvas(), lib, "duo_frame", _duo_elem(), {**card, "_duo": [None, None]})
    assert list(a.get_flattened_data()) == list(b.get_flattened_data())
    # 两槽位中心（91,164)/(91,238) 为黑底板墨迹；组件盒外 (41,114) 无墨
    assert a.getpixel((91, 164))[3] > 0 and a.getpixel((91, 238))[3] > 0
    assert a.getchannel("A").getpixel((41, 114)) == 0


def test_duo_frame_slot_art_masked_and_faction(assets_dir, sample_art):
    """槽位头像 cover 适配槽位盒并按底板 alpha 菱形裁剪；派系小标按 faction 选图。"""
    lib = AssetLibrary(assets_dir)
    card = {"type": "协战", "duo_frame": True,
            "_duo": [_duo_slot(sample_art, "苍叶"), _duo_slot(sample_art, "红莲")]}
    img = render_element(canvas(), lib, "duo_frame", _duo_elem(), card)
    empty = render_element(canvas(), lib, "duo_frame", _duo_elem(),
                           {"type": "协战", "duo_frame": True})
    assert list(img.get_flattened_data()) != list(empty.get_flattened_data())  # 头像注入生效
    # 菱形掩膜：组件盒外 (41,114) 即使有头像也不落墨
    assert img.getchannel("A").getpixel((41, 114)) == 0
    # 无相/缺派系不画小标：与带派系渲染不同
    no_faction = render_element(canvas(), lib, "duo_frame", _duo_elem(),
                                {"type": "协战", "duo_frame": True,
                                 "_duo": [{"art": _duo_slot(sample_art)["art"]},
                                          _duo_slot(sample_art, "无相")]})
    assert list(img.get_flattened_data()) != list(no_faction.get_flattened_data())
    # 派系异色选图：槽位1 苍叶 vs 青岚 渲染不同
    other = render_element(canvas(), lib, "duo_frame", _duo_elem(),
                           {"type": "协战", "duo_frame": True,
                            "_duo": [_duo_slot(sample_art, "青岚"),
                                     _duo_slot(sample_art, "红莲")]})
    assert list(img.get_flattened_data()) != list(other.get_flattened_data())


# ---------- 式神头像预览（render_portrait，duo_frame 单槽位 ×2） ----------

def test_render_portrait_layers_and_scale(assets_dir, sample_art):
    """单槽位合成：空槽=底板+框+派系标有墨迹；头像注入生效；scale=2 比 1 大。"""
    from bwpdiy.render.portrait import render_portrait
    lib = AssetLibrary(assets_dir)
    elem = {"kind": "duo_frame", "pos": [91, 164]}
    art_ref = {"path": str(sample_art), "offset_x": 0, "offset_y": 0,
               "scale": 1.0, "rotate": 0}
    empty = render_portrait(lib, elem, None, "苍叶")
    assert opaque(empty) > 0
    with_art = render_portrait(lib, elem, art_ref, "苍叶")
    assert list(with_art.get_flattened_data()) != list(empty.get_flattened_data())
    small = render_portrait(lib, elem, art_ref, "苍叶", scale=1)
    assert with_art.width > small.width and with_art.height > small.height




def _field_frame_elem():
    return {"kind": "duo_frame", "pos": [91, 91], "back_size": 112,
            "frame_size": 134, "frame_offset": [0, -2]}


def _field_durability_elem():
    return {"kind": "stat", "field": "durability", "pos": [119, 119],
            "icon_size": 70, "num_offset": [1, 3], "font_size": 52}


def test_render_field_portrait_durability_and_independent_transform(assets_dir, sample_art):
    """幻境小图：耐久、独立卡图变换和真实布局坐标均影响输出。"""
    from bwpdiy.render.portrait import render_field_portrait
    lib = AssetLibrary(assets_dir)
    art = {"path": str(sample_art), "offset_x": 0, "offset_y": 0,
           "scale": 1.0, "rotate": 0}
    five = render_field_portrait(lib, _field_frame_elem(), art, 5, _field_durability_elem())
    six = render_field_portrait(lib, _field_frame_elem(), art, 6, _field_durability_elem())
    zero = render_field_portrait(lib, _field_frame_elem(), art, 0, _field_durability_elem())
    moved = render_field_portrait(lib, _field_frame_elem(), {**art, "offset_x": 8},
                                  5, _field_durability_elem())
    moved_stat = render_field_portrait(
        lib, _field_frame_elem(), art, 5,
        {**_field_durability_elem(), "pos": [124, 121]})
    moved_frame = render_field_portrait(
        lib, {**_field_frame_elem(), "pos": [96, 91]}, art, 5,
        _field_durability_elem())
    assert opaque(five) > 0
    assert list(five.get_flattened_data()) != list(six.get_flattened_data())
    assert list(five.get_flattened_data()) != list(zero.get_flattened_data())
    assert list(five.get_flattened_data()) != list(moved.get_flattened_data())
    assert list(five.get_flattened_data()) != list(moved_stat.get_flattened_data())
    assert list(five.get_flattened_data()) != list(moved_frame.get_flattened_data())


def test_field_portrait_default_art_scale_is_two(assets_dir, sample_art):
    """幻境小图缺省卡图缩放为 2；显式 scale=1 仍保留旧构图。"""
    from bwpdiy.render.portrait import render_field_portrait
    lib = AssetLibrary(assets_dir)
    art = {"path": str(sample_art)}
    default = render_field_portrait(lib, _field_frame_elem(), art, 5, _field_durability_elem())
    doubled = render_field_portrait(lib, _field_frame_elem(), {**art, "scale": 2.0},
                                    5, _field_durability_elem())
    single = render_field_portrait(lib, _field_frame_elem(), {**art, "scale": 1.0},
                                   5, _field_durability_elem())
    assert list(default.get_flattened_data()) == list(doubled.get_flattened_data())
    assert list(default.get_flattened_data()) != list(single.get_flattened_data())


def test_render_field_portrait_uses_dedicated_frame_and_glow(assets_dir, monkeypatch):
    from bwpdiy.render.portrait import render_field_portrait
    lib = AssetLibrary(assets_dir)
    base = render_field_portrait(lib, _field_frame_elem(), None, 5,
                                 _field_durability_elem())
    assert list(base.get_flattened_data()) == list(render_field_portrait(
        lib, _field_frame_elem(), None, 5, _field_durability_elem(), glow=True
    ).get_flattened_data())
    disabled = render_field_portrait(lib, _field_frame_elem(), None, 5,
                                     _field_durability_elem(), glow=False)
    assert base.size == disabled.size
    assert list(base.get_flattened_data()) != list(disabled.get_flattened_data())
    original = lib.portrait
    def without_field_highlight(name):
        img = original(name)
        if name == "field_highlight":
            return Image.new("RGBA", img.size, (0, 0, 0, 0))
        return img
    monkeypatch.setattr(lib, "portrait", without_field_highlight)
    bare = render_field_portrait(lib, _field_frame_elem(), None, 5,
                                 _field_durability_elem())
    assert list(base.get_flattened_data()) != list(bare.get_flattened_data())
    with pytest.raises(ValueError, match="泛光"):
        render_field_portrait(lib, _field_frame_elem(), None, 5,
                              _field_durability_elem(), glow="off")


def test_field_portrait_derives_low_glow_from_single_asset(assets_dir, monkeypatch):
    from bwpdiy.render.portrait import render_field_portrait
    lib = AssetLibrary(assets_dir)
    original = lib.portrait

    def without_low_asset(name):
        if name == "field_highlight_low":
            raise AssertionError("低泛光应由银框 alpha 派生")
        return original(name)

    monkeypatch.setattr(lib, "portrait", without_low_asset)
    assert opaque(render_field_portrait(
        lib, _field_frame_elem(), None, 5, _field_durability_elem(), glow=False)) > 0


def test_field_portrait_does_not_overlay_portrait_frame(assets_dir, monkeypatch):
    from bwpdiy.render.portrait import render_field_portrait
    lib = AssetLibrary(assets_dir)
    original = lib.portrait

    def without_legacy_frame(name):
        if name == "frame_1":
            raise AssertionError("幻境小图不得叠加式神头像框")
        return original(name)

    monkeypatch.setattr(lib, "portrait", without_legacy_frame)
    assert opaque(render_field_portrait(
        lib, _field_frame_elem(), None, 5, _field_durability_elem())) > 0


def test_field_portrait_optional_durability_parts(assets_dir):
    from bwpdiy.render.portrait import render_field_portrait
    lib = AssetLibrary(assets_dir)
    def draw(value=5, **options):
        return list(render_field_portrait(
            lib, _field_frame_elem(), None, value, _field_durability_elem(), **options
        ).get_flattened_data())
    bare = draw(with_icon=False, with_number=False)
    assert draw(6, with_icon=False, with_number=False) == bare
    assert draw(6, with_number=False) == draw(with_number=False)
    assert draw(6, with_icon=False) != draw(with_icon=False)
    assert draw(with_number=False) != bare
    assert draw(with_icon=False) != bare


def test_render_field_portrait_rejects_invalid_durability(assets_dir):
    """非法耐久不得被静默截断或转换，避免 BWPro 状态渲染错误。"""
    from bwpdiy.render.portrait import render_field_portrait
    lib = AssetLibrary(assets_dir)
    for value in (-1, True, 1.5, 10000000000):
        with pytest.raises(ValueError, match="耐久"):
            render_field_portrait(lib, _field_frame_elem(), None, value,
                                  _field_durability_elem())
