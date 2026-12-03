import math
from copy import deepcopy

import pytest
from PIL import Image, ImageChops, ImageDraw

from bwpdiy.render import entity_eligible, render_entity, validate_entity_state
from bwpdiy.render.assets import get_library
from bwpdiy.render.entity import _DEFAULT_LAYOUT
from bwpdiy.render.pipeline import _normalize_frame


def make_card(sample_art, **kw):
    card = {
        "type": "式神",
        "name": "sample_art",
        "level": 2,
        "_base_dir": str(sample_art.parent),
        "artwork": {"images": [{"path": sample_art.name}]},
    }
    card.update(kw)
    return card


def make_in_bounds_layout():
    layout = deepcopy(_DEFAULT_LAYOUT)
    layout["elements"]["level"]["pos"] = [48, 72]
    layout["elements"]["power"]["pos"] = [16, 72]
    layout["elements"]["health"]["pos"] = [79, 72]
    return layout


def images_equal(left, right):
    return (left.size == right.size
            and ImageChops.difference(left.convert("RGB"), right.convert("RGB")).getbbox() is None)


@pytest.mark.parametrize("card, expected", [
    ({"type": "式神"}, True),
    ({"type": "形态"}, True),
    ({"type": "法术", "evolve": True}, True),
    ({"type": "战斗", "evolve": True}, True),
    ({"type": "战斗"}, False),
    ({"type": "法术", "evolve": False}, False),
    ({"type": "法术", "evolve": 1}, False),
    ({}, False),
])
def test_entity_eligible(card, expected):
    assert entity_eligible(card) is expected


def test_validate_entity_state_defaults_and_discards_unknown_keys():
    state = {"power": 2, "unknown": "discard"}
    original = dict(state)
    assert validate_entity_state(state) == {
        "level": 1,
        "level_color": "yellow",
        "frame_variant": "norm",
        "power": 2,
        "health": 0,
        "combat_power": 0,
        "shield": 0,
        "energy": None,
        "countdown": None,
        "defeated_countdown": None,
        "art_scale": 1.0,
        "power_color": None,
        "health_color": None,
        "combat_power_color": None,
        "shield_color": None,
    }
    assert state == original


def test_entity_accepts_greyblue_and_orange_level_colors():
    for color in ("greyblue", "orange"):
        assert validate_entity_state({"level_color": color})["level_color"] == color


@pytest.mark.parametrize("value", ["gold", None, 1, True])
def test_entity_rejects_invalid_frame_variant(value):
    with pytest.raises(ValueError, match="frame_variant"):
        validate_entity_state({"frame_variant": value})


def test_entity_frame_variant_inherits_card_and_changes_border(assets_dir, sample_art):
    layout = deepcopy(_DEFAULT_LAYOUT)
    layout["elements"] = {}

    def border(card, state):
        return render_entity(card, state, assets_dir, layout=layout,
                             crop=False).getpixel((48, 1))

    card = make_card(sample_art)
    assert border(card, {}) == border(card, {"frame_variant": "norm"})
    colors = set()
    for variant in ("norm", "blue", "black", "red"):
        inherited = border(make_card(sample_art, frame_variant=variant), {})
        explicit = border(card, {"frame_variant": variant})
        assert inherited == explicit
        colors.add(explicit)
    assert len(colors) == 4
    assert border(card, {"frame_variant": "black"}) == (198, 164, 93, 255)


@pytest.mark.parametrize("field, value", [
    ("power", True), ("health", False),
    ("combat_power", True), ("shield", False),
    ("level", True), ("art_scale", True),
    ("power", -1), ("health", -1),
    ("power", 1.5), ("health", "2"),
    ("combat_power", 1.5), ("shield", "2"),
    ("level", 4), ("level", 1.0),
    ("level_color", "gold"), ("level_color", None),
    ("power_color", "orange"), ("health_color", 1),
    ("combat_power_color", False), ("shield_color", "white"),
    ("power_color", "yellow"),
    ("art_scale", 0), ("art_scale", -1),
    ("art_scale", math.nan), ("art_scale", math.inf),
    ("art_scale", "2"),
])
def test_validate_entity_state_rejects_invalid_values(field, value):
    with pytest.raises(ValueError):
        validate_entity_state({field: value})


def test_validate_entity_state_rejects_non_mapping():
    with pytest.raises(ValueError):
        validate_entity_state([])


@pytest.mark.parametrize("state", [
    {"energy": -1}, {"energy": True},
    {"countdown": -1}, {"countdown": 1.5},
    {"defeated_countdown": -1}, {"defeated_countdown": "inf"},
    {"defeated_countdown": True},
])
def test_entity_rejects_invalid_counter_states(state):
    with pytest.raises(ValueError):
        validate_entity_state(state)


def test_entity_permanent_defeat_accepts_infinity():
    assert validate_entity_state(
        {"defeated_countdown": "infinity"})["defeated_countdown"] == "infinity"


def test_entity_allows_zero_counters_for_integration():
    state = validate_entity_state({"energy": 0, "countdown": 0, "defeated_countdown": 0})
    assert state["energy"] == 0 and state["countdown"] == 0
    assert state["defeated_countdown"] == 0


@pytest.mark.parametrize("field", ["energy", "countdown", "defeated_countdown"])
def test_entity_counter_accepts_ten_digits_and_rejects_eleven(field):
    assert validate_entity_state({field: 10 ** 10 - 1})[field] == 10 ** 10 - 1
    with pytest.raises(ValueError, match="10 位"):
        validate_entity_state({field: 10 ** 10})


def make_counter_layout():
    layout = deepcopy(_DEFAULT_LAYOUT)
    layout["elements"] = {
        "energy": {
            "kind": "counter", "pos": [82, 18], "icon_size": 28,
            "num_offset": [0, 0], "font_size": 24, "stroke_width": 2,
        },
        "countdown": {
            "kind": "counter", "pos": [70, 30], "icon_size": 24,
            "num_offset": [2, -1], "font_size": 24, "stroke_width": 2,
        },
        "defeated": {
            "kind": "counter", "pos": [48, 66], "icon_size": 44,
            "num_offset": [0, 0], "font_size": 40, "stroke_width": 2,
        },
    }
    return layout


def test_entity_counter_asset_and_digit_selection(assets_dir, sample_art, monkeypatch):
    import bwpdiy.render.entity as entity

    lib = get_library(assets_dir)
    badges = []
    digits = []
    infinities = []
    original_badge = lib.stat_badge
    original_digits = entity._render_digits

    def tracked_digits(text, library, font_size, color="white", gap=3):
        digits.append((text, color))
        return original_digits(text, library, font_size, color, gap)

    monkeypatch.setattr(lib, "stat_badge",
                        lambda name: badges.append(name) or original_badge(name))
    monkeypatch.setattr(entity, "_render_digits", tracked_digits)
    monkeypatch.setattr(entity, "_render_infinity",
                        lambda library, font_size: infinities.append(font_size)
                        or Image.new("RGBA", (40, 20)),
                        raising=False)

    def render(state):
        badges.clear()
        digits.clear()
        infinities.clear()
        render_entity(make_card(sample_art), state, assets_dir,
                      layout=make_counter_layout(), crop=False)
        return list(badges), list(digits), list(infinities)

    assert render({"energy": 0}) == (["energy"], [("0", "yellow")], [])
    assert render({"countdown": 2}) == (["countdown"], [("2", "white")], [])
    assert render({"defeated_countdown": 0}) == (
        ["defeated_countdown"], [("0", "white")], [])
    assert render({"energy": 0, "defeated_countdown": 2}) == (
        ["energy", "defeated_countdown"], [("0", "yellow"), ("2", "white")], [])
    assert render({"countdown": 2, "defeated_countdown": 2}) == (
        ["defeated_countdown"], [("2", "white")], [])
    assert render({"defeated_countdown": "infinity"}) == (
        ["defeated_countdown"], [], [40])


@pytest.mark.parametrize("right_state", [{"energy": 0}, {"countdown": 2}])
def test_entity_level_zero_skips_all_counter_layers(
        assets_dir, sample_art, monkeypatch, right_state):
    import bwpdiy.render.entity as entity

    lib = get_library(assets_dir)
    monkeypatch.setattr(lib, "stat_badge",
                        lambda *args: pytest.fail("等级 0 不得读取状态图标"))
    monkeypatch.setattr(entity, "_render_digits",
                        lambda *args: pytest.fail("等级 0 不得渲染数字"))
    monkeypatch.setattr(entity, "_render_infinity",
                        lambda *args: pytest.fail("等级 0 不得渲染无限符号"), raising=False)
    state = {"level": 0, "defeated_countdown": "infinity", **right_state}
    actual = render_entity(make_card(sample_art), state, assets_dir,
                           layout=make_counter_layout())
    expected = render_entity(make_card(sample_art), state, assets_dir,
                             layout={**make_counter_layout(), "elements": {}})
    assert images_equal(actual, expected)


def test_entity_defeat_grays_only_frame_and_artwork(assets_dir, sample_art):
    from PIL import ImageOps

    layout = make_counter_layout()
    layout["elements"] = {}
    base = render_entity(make_card(sample_art), {}, assets_dir,
                         layout=layout, crop=False)
    actual = render_entity(make_card(sample_art), {"defeated_countdown": 2}, assets_dir,
                           layout=layout, crop=False)
    expected = ImageOps.grayscale(base).convert("RGBA")
    expected.putalpha(base.getchannel("A"))
    assert images_equal(actual, expected)
    assert actual.getchannel("A").tobytes() == base.getchannel("A").tobytes()


def test_entity_defeat_preserves_energy_icon_color(assets_dir, sample_art, monkeypatch):
    import bwpdiy.render.entity as entity

    layout = make_counter_layout()
    layout["elements"]["energy"]["pos"] = [48, 72]
    layout["elements"]["defeated"]["enabled"] = False
    lib = get_library(assets_dir)
    monkeypatch.setattr(lib, "stat_badge",
                        lambda name: Image.new("RGBA", (20, 20), (12, 34, 56, 255)))
    monkeypatch.setattr(entity, "_render_digits", lambda *args: None)
    actual = render_entity(make_card(sample_art),
                           {"energy": 0, "defeated_countdown": 2}, assets_dir,
                           layout=layout, crop=False)
    assert actual.getpixel((48, 72)) == (12, 34, 56, 255)


def test_entity_defeated_counter_draws_above_energy(assets_dir, sample_art, monkeypatch):
    import bwpdiy.render.entity as entity

    layout = make_counter_layout()
    layout["elements"]["energy"]["pos"] = [48, 72]
    layout["elements"]["defeated"]["pos"] = [48, 72]
    lib = get_library(assets_dir)
    colors = {"energy": (255, 0, 0, 255), "defeated_countdown": (0, 0, 255, 255)}
    monkeypatch.setattr(lib, "stat_badge",
                        lambda name: Image.new("RGBA", (20, 20), colors[name]))
    monkeypatch.setattr(entity, "_render_digits", lambda *args: None)
    actual = render_entity(make_card(sample_art),
                           {"energy": 0, "defeated_countdown": 2}, assets_dir,
                           layout=layout, crop=False)
    assert actual.getpixel((48, 72)) == (0, 0, 255, 255)


def test_entity_countdown_draws_above_energy(assets_dir, sample_art, monkeypatch):
    import bwpdiy.render.entity as entity

    layout = make_counter_layout()
    layout["elements"]["energy"]["pos"] = [48, 72]
    layout["elements"]["countdown"]["pos"] = [48, 72]
    lib = get_library(assets_dir)
    colors = {"energy": (255, 0, 0, 255), "countdown": (0, 255, 0, 255)}
    monkeypatch.setattr(lib, "stat_badge",
                        lambda name: Image.new("RGBA", (20, 20), colors[name]))
    monkeypatch.setattr(entity, "_render_digits", lambda *args: None)
    actual = render_entity(make_card(sample_art),
                           {"energy": 0, "countdown": 2}, assets_dir,
                           layout=layout, crop=False)
    assert actual.getpixel((48, 72)) == (0, 255, 0, 255)


@pytest.mark.parametrize("element, state", [
    ("energy", {"energy": 0}),
    ("countdown", {"countdown": 2}),
    ("defeated", {"defeated_countdown": 2}),
    ("defeated", {"defeated_countdown": "infinity"}),
])
def test_entity_counter_overflow_expands_work_canvas(
        assets_dir, sample_art, element, state):
    layout = make_counter_layout()
    for name in layout["elements"]:
        layout["elements"][name]["enabled"] = name == element
    layout["elements"][element]["pos"] = [48, 160]
    full = render_entity(make_card(sample_art), state, assets_dir,
                         layout=layout, crop=False)
    assert full.height > 144


@pytest.mark.parametrize("element, state", [
    ("energy", {"energy": 0}),
    ("countdown", {"countdown": 2}),
    ("defeated", {"defeated_countdown": 2}),
    ("defeated", {"defeated_countdown": "infinity"}),
])
def test_entity_counter_ink_overflow_expands_work_canvas(
        assets_dir, sample_art, element, state):
    layout = make_counter_layout()
    for name in layout["elements"]:
        layout["elements"][name]["enabled"] = name == element
    layout["elements"][element]["pos"] = [48, 72]
    layout["elements"][element]["num_offset"] = [0, 100]
    full = render_entity(make_card(sample_art), state, assets_dir,
                         layout=layout, crop=False)
    assert full.height > 144


def test_entity_hidden_countdown_does_not_expand_work_canvas(assets_dir, sample_art):
    layout = make_counter_layout()
    layout["elements"]["countdown"]["pos"] = [1000, 1000]
    full = render_entity(make_card(sample_art),
                         {"countdown": 2, "defeated_countdown": 2}, assets_dir,
                         layout=layout, crop=False)
    assert full.size == (96, 144)


@pytest.mark.parametrize("state, expected_font_size", [
    ({"energy": 0}, 24),
    ({"countdown": 2}, 24),
    ({"defeated_countdown": 3}, 40),
    ({"defeated_countdown": "infinity"}, 40),
])
def test_entity_counter_native_scaling_covers_geometry_and_ink(
        assets_dir, sample_art, monkeypatch, state, expected_font_size):
    import bwpdiy.render.entity as entity

    layout = make_counter_layout()
    base = render_entity(make_card(sample_art), state, assets_dir, layout=layout)
    ink_calls = []
    scaled_elements = []
    original_digits = entity._render_digits
    original_bounds = entity._entity_work_bounds

    def tracked_digits(text, library, font_size, color="white", gap=None):
        ink_calls.append((font_size, gap))
        if gap is None:
            return original_digits(text, library, font_size, color)
        return original_digits(text, library, font_size, color, gap)

    def tracked_infinity(library, font_size):
        ink_calls.append((font_size, None))
        return Image.new("RGBA", (font_size, font_size // 2))

    def tracked_bounds(lib, elements, current_state, factor=1.0):
        scaled_elements.append(deepcopy(elements))
        return original_bounds(lib, elements, current_state, factor)

    monkeypatch.setattr(entity, "_render_digits", tracked_digits)
    monkeypatch.setattr(entity, "_render_infinity", tracked_infinity, raising=False)
    monkeypatch.setattr(entity, "_entity_work_bounds", tracked_bounds)
    scaled = render_entity(make_card(sample_art), state, assets_dir,
                           layout=layout, width=base.width * 2)

    assert scaled.size == (base.width * 2, base.height * 2)
    assert ink_calls[-1][0] == expected_font_size * 2
    if state.get("defeated_countdown") != "infinity":
        assert ink_calls[-1][1] is None
    for name in ("energy", "countdown", "defeated"):
        before = layout["elements"][name]
        after = scaled_elements[-1][name]
        for key in ("pos", "num_offset"):
            assert after[key] == [value * 2 for value in before[key]]
        for key in ("icon_size", "font_size", "stroke_width"):
            assert after[key] == before[key] * 2
        assert "_digit_gap" not in after


def test_entity_native_size_and_zero_stats(assets_dir, sample_art, monkeypatch):
    import bwpdiy.render.entity as entity

    card = make_card(sample_art)
    state = {"power": 0, "health": 0, "combat_power": 0, "shield": 0}
    lib = get_library(assets_dir)
    badges = []
    original_badge = lib.stat_badge
    monkeypatch.setattr(lib, "stat_badge",
                        lambda name: badges.append(name) or original_badge(name))
    digits = []
    original_digits = entity._render_digits
    monkeypatch.setattr(entity, "_render_digits",
                        lambda text, *args: digits.append(text) or original_digits(text, *args))

    image = render_entity(card, state, assets_dir,
                          layout=make_in_bounds_layout(), crop=False)

    assert image.size == (96, 144)
    assert image.mode == "RGBA"
    assert "power" in badges and "health" in badges
    assert digits == ["0", "0"]


def test_entity_negative_combat_power_and_shield_keep_minus_sign(
        assets_dir, sample_art, monkeypatch):
    import bwpdiy.render.entity as entity

    digits = []
    signs = []
    original = entity._render_digits
    original_sign = entity._render_sign
    monkeypatch.setattr(entity, "_render_digits",
                        lambda text, *args: digits.append(text) or original(text, *args))
    monkeypatch.setattr(entity, "_render_sign",
                        lambda lib, name, size, *args: signs.append((name, size))
                        or original_sign(lib, name, size, *args))
    render_entity(make_card(sample_art),
                  {"power": 2, "health": 4, "combat_power": -3, "shield": -6},
                  assets_dir)
    assert digits == ["2", "4", "3", "6"]
    default_sign_size = _DEFAULT_LAYOUT["elements"]["combat_power"]["sign_size_minus"]
    assert signs == [("minus", default_sign_size), ("minus", default_sign_size)]
    signs.clear()
    render_entity(make_card(sample_art), {"combat_power": 3, "shield": 6}, assets_dir)
    assert signs == []

    layout = deepcopy(_DEFAULT_LAYOUT)
    layout["elements"]["combat_power"]["sign_size_minus"] = 7
    layout["elements"]["shield"]["sign_size_minus"] = 15
    base = render_entity(make_card(sample_art), {"combat_power": -3, "shield": -6},
                         assets_dir, layout=layout)
    assert signs == [("minus", 7), ("minus", 15)]
    signs.clear()
    scaled = render_entity(make_card(sample_art), {"combat_power": -3, "shield": -6},
                           assets_dir, layout=layout, width=base.width * 2)
    assert scaled.width == base.width * 2
    assert signs[-2:] == [("minus", 14), ("minus", 30)]


def test_entity_stat_digits_use_shared_font_scaled_spacing(assets_dir, sample_art, monkeypatch):
    import bwpdiy.render.entity as entity

    calls = []
    original = entity._render_digits

    def tracked(text, library, font_size, color="white", gap=None):
        calls.append((text, font_size, gap))
        if gap is None:
            return original(text, library, font_size, color)
        return original(text, library, font_size, color, gap)

    monkeypatch.setattr(entity, "_render_digits", tracked)
    render_entity(make_card(sample_art),
                  {"power": 41, "health": 22, "combat_power": 31, "shield": 12},
                  assets_dir)

    assert calls == [("41", 24, None), ("22", 24, None),
                     ("31", 22, None), ("12", 22, None)]


@pytest.mark.parametrize("field", ["power", "health", "combat_power", "shield"])
def test_entity_stat_colors_render_with_shared_bitmap_assets(assets_dir, sample_art, field):
    """四个小卡数值均接受 <field>_color，并复用大卡的红/绿/紫位图资源。"""
    card = make_card(sample_art)
    state = {"power": 3, "health": 4, "combat_power": 2, "shield": 2}
    base = render_entity(card, state, assets_dir, crop=False)
    for color in ("red", "green", "purple"):
        colored_state = {**state, f"{field}_color": color}
        assert validate_entity_state(colored_state)[f"{field}_color"] == color
        colored = render_entity(card, colored_state, assets_dir, crop=False)
        assert not images_equal(base, colored)


def test_entity_stat_color_inherited_from_card(assets_dir, sample_art):
    """state 未指定颜色时继承卡牌同名字段；显式 state 颜色覆盖卡牌。"""
    card = make_card(sample_art, power_color="red")
    inherited = render_entity(card, {"power": 3}, assets_dir, crop=False)
    explicit = render_entity(card, {"power": 3, "power_color": "red"}, assets_dir, crop=False)
    overridden = render_entity(card, {"power": 3, "power_color": "green"}, assets_dir, crop=False)
    assert images_equal(inherited, explicit)
    assert not images_equal(inherited, overridden)


@pytest.mark.parametrize("color", ["white", "yellow"])
def test_entity_stat_color_inheritance_ignores_counter_only_colors(
        assets_dir, sample_art, color):
    baseline = render_entity(make_card(sample_art), {"power": 3}, assets_dir, crop=False)
    inherited = render_entity(make_card(sample_art, power_color=color),
                              {"power": 3}, assets_dir, crop=False)
    assert images_equal(inherited, baseline)


@pytest.mark.parametrize("value, expected", [
    (2, "combat_power"),
    (-2, "weak"),
    (0, None),
])
def test_entity_combat_power_picks_badge(assets_dir, sample_art, monkeypatch,
                                        value, expected):
    """小卡战力/乏力必须读取 stats 大图标，而非描述文本的 icons 小图。"""
    lib = get_library(assets_dir)
    names = []
    original = lib.stat_badge
    monkeypatch.setattr(lib, "stat_badge",
                        lambda name: names.append(name) or original(name))
    monkeypatch.setattr(lib, "icon", lambda name: pytest.fail(
        f"对局小卡战力/乏力不得使用 icons 小图: {name}"))
    render_entity(make_card(sample_art, type="形态"),
                  {"combat_power": value}, assets_dir)
    combat_badges = [name for name in names if name in ("combat_power", "weak")]
    assert combat_badges == ([expected] if expected else [])


@pytest.mark.parametrize("value, expected", [
    (3, "shield"),
    (-3, "combat_fragile_2"),
    (0, None),
])
def test_entity_shield_picks_badge(assets_dir, sample_art, monkeypatch,
                                  value, expected):
    lib = get_library(assets_dir)
    names = []
    original = lib.stat_badge
    monkeypatch.setattr(lib, "stat_badge",
                        lambda name: names.append(name) or original(name))
    render_entity(make_card(sample_art, type="形态"), {"shield": value}, assets_dir)
    shields = [name for name in names
               if name in ("shield", "combat_fragile_2")]
    assert shields == ([expected] if expected else [])


def test_entity_signed_modifiers_pick_icons(assets_dir, sample_art, monkeypatch):
    card = make_card(sample_art, type="形态")
    lib = get_library(assets_dir)
    names = []
    original = lib.stat_badge
    monkeypatch.setattr(lib, "stat_badge",
                        lambda name: names.append(name) or original(name))
    monkeypatch.setattr(lib, "icon", lambda name: pytest.fail(
        f"对局小卡战力/乏力不得使用 icons 小图: {name}"))
    render_entity(card, {"combat_power": -2, "shield": 3}, assets_dir)
    assert "weak" in names and "shield" in names


@pytest.mark.parametrize("color", [
    "yellow", "cyan", "purple", "red", "blue", "brown", "greyblue", "orange",
])
def test_entity_level_colors(assets_dir, sample_art, monkeypatch, color):
    lib = get_library(assets_dir)
    calls = []
    original = lib.level_num
    monkeypatch.setattr(lib, "level_num",
                        lambda n, c="yellow": calls.append((n, c)) or original(n, c))
    monkeypatch.setattr(lib, "level_star",
                        lambda: pytest.fail("对局式神不得绘制觉醒星"))
    render_entity(make_card(sample_art),
                  {"level": 3, "level_color": color}, assets_dir)
    assert calls == [(3, color)]


@pytest.mark.parametrize("card_level, card_color, expected", [
    (2, "cyan", (2, "cyan")),
    (9, "gold", (1, "yellow")),
    (None, None, (1, "yellow")),
])
def test_entity_level_defaults_come_from_valid_card_values(
        assets_dir, sample_art, monkeypatch, card_level, card_color, expected):
    lib = get_library(assets_dir)
    calls = []
    original = lib.level_num
    monkeypatch.setattr(lib, "level_num",
                        lambda n, c="yellow": calls.append((n, c)) or original(n, c))
    render_entity(make_card(sample_art, level=card_level, level_color=card_color),
                  {}, assets_dir)
    assert calls == [expected]


@pytest.mark.parametrize("source", ["state", "card"])
def test_entity_non_string_level_color_handling(assets_dir, sample_art, source):
    if source == "state":
        with pytest.raises(ValueError):
            render_entity(make_card(sample_art), {"level_color": []}, assets_dir)
        return
    invalid = render_entity(make_card(sample_art, level_color=[]), {}, assets_dir)
    fallback = render_entity(make_card(sample_art, level_color=None), {}, assets_dir)
    assert images_equal(invalid, fallback)


def test_entity_art_scale_replaces_source_scale_and_maps_offsets(
        assets_dir, sample_art, monkeypatch):
    import bwpdiy.render.entity as entity

    source = {"path": sample_art.name, "scale": 99,
              "offset_x": 128, "offset_y": -64}
    card = make_card(sample_art, artwork={"images": [source]})
    calls = []
    original = entity.fit_artwork

    def capture(*args, **kwargs):
        calls.append((args, kwargs))
        return original(*args, **kwargs)

    monkeypatch.setattr(entity, "fit_artwork", capture)
    monkeypatch.setattr(entity, "frame_art_window_center", lambda frame: (256, 256))
    scaled = render_entity(card, {"art_scale": 2}, assets_dir, crop=False)
    args, kwargs = calls[-1]
    inner_size = args[1]
    assert args[2] == 128 * inner_size[0] / 512
    assert args[3] == -64 * inner_size[0] / 512 - inner_size[1] * 0.04
    assert args[4] == 2
    assert kwargs["cover_base"] is not None

    card["artwork"]["images"][0]["scale"] = 1
    unscaled = render_entity(card, {"art_scale": 2}, assets_dir, crop=False)
    assert images_equal(scaled, unscaled)
    smaller = render_entity(card, {"art_scale": 1}, assets_dir, crop=False)
    assert not images_equal(scaled, smaller)


def test_entity_rejects_oversized_artwork_before_resize(
        assets_dir, sample_art, monkeypatch):
    import bwpdiy.render.entity as entity
    from PIL import Image

    def forbidden_resize(self, *args, **kwargs):
        pytest.fail("超限对局卡图不得进入 resize")

    monkeypatch.setattr(entity, "_normalize_frame", lambda frame: frame)
    monkeypatch.setattr(entity, "_render_digits", lambda *args: None)
    monkeypatch.setattr(Image.Image, "resize", forbidden_resize)
    with pytest.raises(ValueError, match="超像素上限"):
        render_entity(make_card(sample_art), {"art_scale": 1e100}, assets_dir)


@pytest.mark.parametrize("ref", [
    {"offset_x": 40},
    {"offset_y": -30},
    {"rotate": 37},
])
def test_entity_inherits_source_offset_and_rotation(assets_dir, sample_art, ref):
    base = make_card(sample_art)
    changed = make_card(sample_art, artwork={"images": [
        {"path": sample_art.name, **ref},
    ]})
    assert not images_equal(render_entity(base, {}, assets_dir, crop=False),
                            render_entity(changed, {}, assets_dir, crop=False))


def test_entity_crop_is_tight_and_reports_origin(assets_dir, sample_art):
    card = make_card(sample_art)
    layout = make_in_bounds_layout()
    full = render_entity(card, {}, assets_dir, layout=layout, crop=False)
    alpha = full.getchannel("A").point(lambda value: 255 if value > 10 else 0)
    bbox = alpha.getbbox()
    assert bbox is not None
    info = {}
    cropped = render_entity(card, {}, assets_dir, layout=layout, crop=True, info=info)
    assert cropped.size == (bbox[2] - bbox[0], bbox[3] - bbox[1])
    assert info["crop_origin"] == bbox[:2]
    cropped_alpha = cropped.getchannel("A").point(lambda value: 255 if value > 10 else 0)
    assert cropped_alpha.getbbox() == (0, 0, cropped.width, cropped.height)


def test_entity_crop_keeps_level_overflow(assets_dir, sample_art):
    card = make_card(sample_art)
    baseline = render_entity(card, {}, assets_dir)
    layout = deepcopy(_DEFAULT_LAYOUT)
    layout["elements"]["level"]["pos"] = [48, 160]
    info = {}
    cropped = render_entity(card, {}, assets_dir, layout=layout, info=info)
    assert cropped.height > baseline.height
    assert info["crop_origin"][1] == 1
    assert cropped.getchannel("A").getbbox()[3] == cropped.height


def test_entity_level_zero_only_renders_frame_and_artwork(
        assets_dir, sample_art, monkeypatch):
    import bwpdiy.render.entity as entity

    layout = deepcopy(_DEFAULT_LAYOUT)
    without_elements = deepcopy(layout)
    without_elements["elements"] = {}
    lib = get_library(assets_dir)
    monkeypatch.setattr(lib, "level_base",
                        lambda: pytest.fail("等级 0 不得读取等级底座"))
    monkeypatch.setattr(lib, "level_num",
                        lambda *args: pytest.fail("等级 0 不得读取勾玉"))
    monkeypatch.setattr(lib, "stat_badge",
                        lambda *args: pytest.fail("等级 0 不得读取数值图标"))
    monkeypatch.setattr(lib, "icon",
                        lambda *args: pytest.fail("等级 0 不得读取状态图标"))
    monkeypatch.setattr(entity, "_render_digits",
                        lambda *args: pytest.fail("等级 0 不得渲染数值"))
    state = {"level": 0, "power": 12, "health": 34,
             "combat_power": 11, "shield": -22}
    actual = render_entity(make_card(sample_art), state, assets_dir, layout=layout)
    expected = render_entity(make_card(sample_art), state, assets_dir,
                             layout=without_elements)
    assert images_equal(actual, expected)
    assert validate_entity_state({"level": 0})["level"] == 0


def test_entity_rejects_ineligible_source(assets_dir, sample_art):
    with pytest.raises(ValueError, match="不支持"):
        render_entity(make_card(sample_art, type="战斗"), {}, assets_dir)


def test_entity_artwork_path_escape_rejected(assets_dir, sample_art):
    card = make_card(sample_art, artwork={"images": [{"path": "../outside.png"}]})
    with pytest.raises(ValueError, match="越出基准目录"):
        render_entity(card, {}, assets_dir)


def test_entity_frame_window_correction(assets_dir, sample_art, monkeypatch):
    import bwpdiy.render.entity as entity

    monkeypatch.setattr(entity, "frame_art_window_center", lambda frame: (255, 169.5))
    captured = {}
    original = entity.fit_artwork

    def capture(img, target, offset_x, offset_y, scale, cover_base):
        captured.update(target=target, x=offset_x, y=offset_y)
        return original(img, target, offset_x, offset_y, scale, cover_base)

    monkeypatch.setattr(entity, "fit_artwork", capture)
    card = make_card(sample_art, artwork={"images": [{
        "path": sample_art.name, "offset_y": 8,
    }]})
    layout = deepcopy(_DEFAULT_LAYOUT)
    layout["art_window"]["offset_y"] = 2
    render_entity(card, {}, assets_dir, layout=layout)
    assert captured["target"] == (84, 132)
    assert captured["y"] == 8 * 84 / 512 + (256 - 169.5) * 84 / 512 + 2 - 132 * 0.04


def test_entity_custom_window_without_frame_correction(assets_dir, sample_art, monkeypatch):
    import bwpdiy.render.entity as entity

    captured = {}
    original = entity.fit_artwork

    def capture(img, target, offset_x, offset_y, scale, cover_base):
        captured.update(target=target, x=offset_x, y=offset_y)
        return original(img, target, offset_x, offset_y, scale, cover_base)

    monkeypatch.setattr(entity, "fit_artwork", capture)
    monkeypatch.setattr(entity, "frame_art_window_center", lambda frame: (255, 100))
    card = make_card(sample_art, artwork={"images": [{
        "path": sample_art.name, "offset_x": 12, "offset_y": 8,
    }]})
    layout = deepcopy(_DEFAULT_LAYOUT)
    layout["art_window"] = {
        "center": [40, 50], "width": 60, "height": 100,
        "frame_center": False, "offset_y": -3,
    }
    render_entity(card, {}, assets_dir, layout=layout)
    assert captured == {"target": (60, 100), "x": 12 * 60 / 512,
                        "y": 8 * 60 / 512 - 3 - 100 * 0.04}


@pytest.mark.parametrize("code", ["form", "combat", "spell", "field"])
@pytest.mark.parametrize("variant", ["norm", "red", "blue", "black"])
def test_real_frames_use_largest_enclosed_transparent_window(assets_dir, code, variant):
    from bwpdiy.render.entity import frame_art_window_center

    frame = _normalize_frame(get_library(assets_dir).frame(code, variant))
    center_x, center_y = frame_art_window_center(frame)
    assert 0 <= center_x <= 512
    assert 0 <= center_y <= 512
    if (code, variant) == ("form", "red"):
        assert center_y == pytest.approx(168.5, abs=1)
        assert center_y != pytest.approx(247, abs=1)


def test_frame_window_ignores_edge_opening_and_smaller_hole():
    from bwpdiy.render.entity import frame_art_window_center

    frame = Image.new("RGBA", (30, 20), (255, 255, 255, 255))
    draw = ImageDraw.Draw(frame)
    draw.rectangle((0, 0, 0, 5), fill=(0, 0, 0, 0))
    draw.rectangle((2, 2, 7, 7), fill=(0, 0, 0, 127))
    draw.rectangle((12, 2, 25, 15), fill=(0, 0, 0, 0))
    assert frame_art_window_center(frame) == (19, 9)


def test_frame_window_requires_enclosed_transparency():
    from bwpdiy.render.entity import frame_art_window_center

    with pytest.raises(ValueError, match="牌框缺少封闭卡图窗"):
        frame_art_window_center(Image.new("RGBA", (10, 10), (0, 0, 0, 0)))


@pytest.mark.parametrize("field, value", [
    ("width", 0), ("height", -1), ("width", math.nan),
    ("height", math.inf), ("width", True),
])
def test_entity_rejects_invalid_art_window(assets_dir, sample_art, field, value):
    layout = deepcopy(_DEFAULT_LAYOUT)
    layout["art_window"][field] = value
    with pytest.raises(ValueError, match="卡图窗"):
        render_entity(make_card(sample_art), {}, assets_dir, layout=layout)


def test_entity_rejects_oversized_art_window(assets_dir, sample_art):
    layout = deepcopy(_DEFAULT_LAYOUT)
    layout["art_window"].update(width=8001, height=8000)
    with pytest.raises(ValueError, match="卡图窗"):
        render_entity(make_card(sample_art), {}, assets_dir, layout=layout)


def test_entity_rejects_rounded_oversized_window_before_allocation(
        assets_dir, sample_art, monkeypatch):
    import bwpdiy.render.entity as entity

    layout = deepcopy(_DEFAULT_LAYOUT)
    layout["art_window"].update(
        width=8000.50001, height=7999.5, frame_center=False)
    monkeypatch.setattr(
        entity, "fit_artwork",
        lambda *args, **kwargs: pytest.fail("超限内窗不得进入卡图分配"))
    with pytest.raises(ValueError, match="卡图窗面积超像素上限"):
        render_entity(make_card(sample_art), {}, assets_dir, layout=layout)


def test_entity_crop_keeps_left_and_top_overflow(assets_dir, sample_art):
    layout = make_in_bounds_layout()
    layout["elements"]["level"]["pos"] = [-20, -20]
    info = {}
    cropped = render_entity(make_card(sample_art), {}, assets_dir,
                            layout=layout, info=info)
    assert info["crop_origin"][0] < 0
    assert info["crop_origin"][1] < 0
    alpha = cropped.getchannel("A").point(lambda value: 255 if value > 10 else 0)
    assert alpha.getbbox() == (0, 0, cropped.width, cropped.height)


def test_entity_work_canvas_keeps_stat_digit_offset_overflow(assets_dir, sample_art):
    layout = make_in_bounds_layout()
    layout["elements"]["level"]["enabled"] = False
    layout["elements"]["health"]["enabled"] = False
    layout["elements"]["power"].update(pos=[48, 72], num_offset=[0, 100])
    full = render_entity(make_card(sample_art), {"power": 2}, assets_dir,
                         layout=layout, crop=False)
    assert full.height > 144
    assert full.getchannel("A").getbbox()[3] == full.height


def test_entity_disabled_and_zero_modifiers_do_not_expand_work_canvas(
        assets_dir, sample_art):
    layout = make_in_bounds_layout()
    layout["elements"]["level"].update(pos=[1000, 1000], enabled=False)
    layout["elements"]["combat_power"]["pos"] = [1000, 1000]
    layout["elements"]["shield"]["pos"] = [1000, 1000]
    full = render_entity(make_card(sample_art), {}, assets_dir,
                         layout=layout, crop=False)
    assert full.size == (96, 144)


@pytest.mark.parametrize("field", ["power", "health", "combat_power", "shield"])
def test_validate_entity_state_accepts_ten_digits_and_rejects_eleven(field):
    assert validate_entity_state({field: 10 ** 10 - 1})[field] == 10 ** 10 - 1
    with pytest.raises(ValueError, match="10 位"):
        validate_entity_state({field: 10 ** 10})


@pytest.mark.parametrize("element, key, value", [
    ("level", "pos", [math.nan, 0]),
    ("level", "pos", [math.inf, 0]),
    ("level", "pos", [True, 0]),
    ("level", "pos", [5000, 0]),
    ("level", "base_size", 0),
    ("level", "base_size", 1025),
    ("level", "num_size", math.inf),
    ("level", "num_offset", [0, 5000]),
    ("power", "icon_size", True),
    ("power", "icon_size", 1025),
    ("power", "font_size", 0),
    ("power", "font_size", 257),
    ("power", "font_size", 24.5),
    ("power", "stroke_width", -1),
    ("power", "stroke_width", 33),
    ("power", "num_offset", [math.inf, 0]),
    ("combat_power", "sign_size_minus", 0),
    ("shield", "sign_size_minus", 1025),
    ("energy", "pos", [True, 0]),
    ("energy", "pos", [5000, 0]),
    ("energy", "num_offset", [math.inf, 0]),
    ("energy", "icon_size", 1025),
    ("energy", "font_size", 0),
    ("energy", "stroke_width", 33),
    ("defeated", "pos", [True, 0]),
    ("defeated", "pos", [5000, 0]),
    ("defeated", "num_offset", [math.inf, 0]),
    ("defeated", "icon_size", 1025),
    ("defeated", "font_size", 0),
    ("defeated", "stroke_width", 33),
])
def test_entity_rejects_invalid_layout_before_allocation(
        assets_dir, sample_art, monkeypatch, element, key, value):
    import bwpdiy.render.entity as entity

    layout = make_in_bounds_layout()
    layout["elements"][element][key] = value
    monkeypatch.setattr(
        entity, "fit_artwork",
        lambda *args, **kwargs: pytest.fail("非法布局不得进入卡图分配"))
    monkeypatch.setattr(
        entity, "_render_digits",
        lambda *args, **kwargs: pytest.fail("非法布局不得进入数字图分配"))
    with pytest.raises(ValueError):
        render_entity(make_card(sample_art),
                      {"combat_power": -1, "shield": -1,
                       "energy": 0, "defeated_countdown": 2}, assets_dir, layout=layout)


@pytest.mark.parametrize("key, value", [
    ("center", [5000, 0]),
    ("center", [math.nan, 0]),
    ("offset_y", math.inf),
    ("offset_y", True),
])
def test_entity_rejects_unbounded_art_window_coordinates_before_allocation(
        assets_dir, sample_art, monkeypatch, key, value):
    import bwpdiy.render.entity as entity

    layout = deepcopy(_DEFAULT_LAYOUT)
    layout["art_window"][key] = value
    monkeypatch.setattr(
        entity, "fit_artwork",
        lambda *args, **kwargs: pytest.fail("非法内窗不得进入卡图分配"))
    with pytest.raises(ValueError, match="卡图窗"):
        render_entity(make_card(sample_art), {}, assets_dir, layout=layout)


def test_entity_rejects_excessive_art_window_side_before_allocation(
        assets_dir, sample_art, monkeypatch):
    import bwpdiy.render.entity as entity

    layout = deepcopy(_DEFAULT_LAYOUT)
    layout["art_window"].update(width=10000, height=1, frame_center=False)
    monkeypatch.setattr(
        entity, "fit_artwork",
        lambda *args, **kwargs: pytest.fail("超限内窗不得进入卡图分配"))
    with pytest.raises(ValueError, match="卡图窗宽高超尺寸上限"):
        render_entity(make_card(sample_art), {}, assets_dir, layout=layout)


@pytest.mark.parametrize("pos, message", [
    ([4000, 4000], "工作画布面积超像素上限"),
    ([4096, 4096], "工作画布宽高超尺寸上限"),
])
def test_entity_rejects_excessive_work_canvas_before_allocation(
        assets_dir, sample_art, monkeypatch, pos, message):
    import bwpdiy.render.entity as entity

    layout = make_in_bounds_layout()
    layout["elements"]["level"]["pos"] = pos
    monkeypatch.setattr(
        entity, "fit_artwork",
        lambda *args, **kwargs: pytest.fail("超限工作画布不得进入卡图分配"))
    with pytest.raises(ValueError, match=message):
        render_entity(make_card(sample_art), {}, assets_dir, layout=layout)
