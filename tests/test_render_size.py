"""普通卡牌、对局小卡、头像的原生目标尺寸渲染。"""

import pytest
from PIL import Image

from bwpdiy.render.assets import AssetLibrary
from bwpdiy.render.portrait import render_field_portrait, render_portrait
from bwpdiy.render.entity import render_entity
from bwpdiy.render.layout import load_layouts
from bwpdiy.render.pipeline import render_card
from bwpdiy.render.size import fit_target_canvas, resolve_target_size


def _card(sample_art):
    return {"type": "式神", "name": "尺寸样卡", "power": 3, "health": 4,
            "description": "[[测试]]文本#ll。", "_base_dir": str(sample_art.parent),
            "artwork": {"images": [{"path": sample_art.name, "offset_x": 3,
                                     "offset_y": -2}]}}


def test_resolve_target_size_and_invalid_inputs():
    assert resolve_target_size((263, 512), None, None) is None
    assert resolve_target_size((263, 512), 526, None) == (526, 1024)
    assert resolve_target_size((263, 512), None, 1024) == (526, 1024)
    assert resolve_target_size((263, 512), 526, 1024) == (526, 1024)
    assert resolve_target_size((100, 100), 50, 51) == (50, 51)
    for width, height in ((100, 200), (0, None), (-1, None), (True, None),
                          (None, 1.5), (8193, None), (8192, 8192)):
        with pytest.raises(ValueError):
            resolve_target_size((263, 512), width, height)


def test_fit_target_canvas_only_crops_or_pads():
    image = Image.new("RGBA", (3, 3), "red")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(Image.Image, "resize", lambda *_args: pytest.fail("不得重采样成品"))
        out = fit_target_canvas(image, (5, 2))
    assert out.size == (5, 2)
    assert out.getpixel((0, 0)) == (255, 0, 0, 255)
    assert out.getpixel((4, 1)) == (0, 0, 0, 0)


def test_card_native_size_and_default_pixel_compatibility(assets_dir, sample_art):
    card = _card(sample_art)
    base = render_card(card, assets_dir)
    same = render_card(card, assets_dir, width=base.width, height=base.height)
    assert same.tobytes() == base.tobytes()




def test_entity_native_size_and_level_zero(assets_dir, sample_art):
    card = _card(sample_art)
    state = {"level": 0, "level_color": "yellow", "power": 12, "health": 34,
             "combat_power": 11, "shield": -22, "art_scale": 1}
    base = render_entity(card, state, assets_dir)
    same = render_entity(card, state, assets_dir, width=base.width, height=base.height)
    assert same.tobytes() == base.tobytes()
    doubled = render_entity(card, state, assets_dir, height=base.height * 2)
    assert doubled.size == (base.width * 2, base.height * 2)
    assert doubled.getpixel((doubled.width // 2, doubled.height - 2))[3] > 0
    assert doubled.getpixel((doubled.width - 2, doubled.height // 2))[3] > 0
    with pytest.raises(ValueError, match="比例不一致"):
        render_entity(card, state, assets_dir, width=base.width, height=base.height * 2)


def test_entity_native_size_scales_beyond_unscaled_element_limits(assets_dir, sample_art):
    """原生放大后的合法字体/坐标不得再套用未放大的布局上限。"""
    card = _card(sample_art)
    state = {"energy": 0, "countdown": 1}
    layout = load_layouts(assets_dir)["对局式神"]
    base = render_entity(card, state, assets_dir, layout=layout)
    enlarged = render_entity(card, state, assets_dir, layout=layout,
                             height=base.height * 11)
    assert enlarged.size == (base.width * 11, base.height * 11)


def test_portrait_native_square_size_with_and_without_frame(assets_dir, sample_art):
    lib = AssetLibrary(assets_dir)
    elem = load_layouts(assets_dir)["协战"]["elements"]["duo_frame"]
    art = {"path": str(sample_art), "offset_x": 2, "offset_y": 3}
    for with_frame in (True, False):
        base = render_portrait(lib, elem, art, "红莲", with_frame=with_frame)
        same = render_portrait(lib, elem, art, "红莲", with_frame=with_frame,
                               width=base.width, height=base.height)
        assert same.tobytes() == base.tobytes()
        doubled = render_portrait(lib, elem, art, "红莲", with_frame=with_frame,
                                  width=base.width * 2, height=base.width * 2)
        assert doubled.size == (base.width * 2, base.height * 2)
    with pytest.raises(ValueError, match="比例不一致"):
        render_portrait(lib, elem, art, "红莲", width=200, height=100)


def test_field_portrait_native_square_size(assets_dir, sample_art):
    lib = AssetLibrary(assets_dir)
    layouts = load_layouts(assets_dir)
    field = layouts["幻境小图"]["elements"]
    elem = field["duo_frame"]
    durability_elem = field["durability"]
    art = {"path": str(sample_art), "offset_x": 2, "offset_y": 3}
    base = render_field_portrait(lib, elem, art, 12, durability_elem)
    same = render_field_portrait(lib, elem, art, 12, durability_elem,
                                 width=base.width, height=base.height)
    assert same.tobytes() == base.tobytes()
    doubled = render_field_portrait(lib, elem, art, 12, durability_elem,
                                    width=base.width * 2)
    by_height = render_field_portrait(lib, elem, art, 12, durability_elem,
                                      height=base.height * 2)
    assert doubled.size == by_height.size == (base.width * 2, base.height * 2)
    with pytest.raises(ValueError, match="比例不一致"):
        render_field_portrait(lib, elem, art, 12, durability_elem,
                              width=200, height=100)
