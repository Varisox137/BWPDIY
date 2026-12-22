"""卡牌 yaml schema 校验：按类型白名单（保存时执行），错误信息中文并指出字段名。

stat 数值字段口径与 render/badges.py `_STAT_MATRIX` 对齐（store 不 import render，手工同步）：
式神/形态 power+health、幻境 durability 为非负整数（plain）；
战斗 power+/shield+、觉醒法术 power+/health+ 为整数（signed）；表外组合一律非法。

框品 frame_variant（norm/blue/black/red）全类型可携带（可选，缺省 norm；式神牌框同形态）。

协战另可携带可选布尔 duo_frame（双式神框渲染开关，缺省不绘制、不写进 yaml）。

全类型另可携带可选 layout 单卡布局覆盖段（{elements/text_regions: {名称: {键: 值}}} 稀疏结构，
渲染时合并覆盖该卡类型的全局布局；只校验形状，键名合法性由渲染层兜底）。

主要式神与幻境可携带可选 portrait 小图变换段（{offset_x, offset_y, scale, rotate} + 可选布尔
frame 框开关，全可缺省；协战双式神框取式神卡图作头像时套用变换，口径同 artwork）。
幻境另有 icon/number/glow 布尔预览开关（缺省均 true），保存与备份前统一剔除。
式神、形态与可觉醒类型另可携带 entity_art={offset_x,offset_y,scale,rotate} 小卡卡图变换。

扩展功能字段（均可选）：level_color 勾玉颜色（yellow/cyan/purple/red/blue/brown/greyblue/orange，
缺省 yellow，凡可带 level 的类型皆可携带）；level 全类型可缺省（缺省 = 无等级，衍生牌/无等级卡口粮，
GUI 等级下拉 0 = 删 level 键）；rarity 全类型可缺省（缺省 = 无稀有度，衍生牌口径，
对齐 BWPro token 卡 rarity 须缺省）；非式神、非协战卡另可携带布尔 token（衍生卡自动编号号段标记）；
式神另可携带可选 faction_style 派系样式
（1/2/3，缺省 2）；卡牌与机制另可携带 inline_faction_style 内嵌派系样式
（1/2/3，缺省 1）；各 stat 字段可带 <field>_color 数值变色（red/green/purple，缺省白）。
"""

from __future__ import annotations

import copy
import datetime
import math
import re

CARD_TYPES = ("式神", "战斗", "法术", "形态", "幻境", "协战")
FACTIONS = ("红莲", "紫岩", "青岚", "苍叶", "无相")
RARITIES = ("N", "R", "SR", "SSR")
LEVELS = (1, 2, 3)
FRAME_VARIANTS = ("norm", "blue", "black", "red")
LEVEL_COLORS = ("yellow", "cyan", "purple", "red", "blue", "brown", "greyblue", "orange")
FACTION_STYLES = (1, 2, 3)
TEXT_LAYOUT_MODES = ("smart", "wrap", "off")

_COMMON_FIELDS = ("type", "name", "id", "description", "version_date", "inline_faction_style",
                  "text_layout", "text_font_size")
_SHIKIGAMI_ONLY = ("faction",)
# 式神分支的可选渲染段；幻境在 _allowed_fields 中单独开放同名 portrait。
# portrait 为独立小图变换（offset_x/offset_y/scale/rotate + frame，全可缺省）。
_SHIKIGAMI_RENDER_FIELDS = ("portrait", "entity_art")
# 扩展功能字段：勾玉颜色（凡可带等级者皆可）、式神等级/派系样式
_MARK_FIELDS = ("level_color",)
_NON_SHIKIGAMI_FIELDS = ("level", "rarity", "special_type")
# 所属式神按名关联：常规非式神卡单引用 shikigami；协战双引用 shikigami1/shikigami2
_ASSIST_FIELDS = ("shikigami1", "shikigami2")
# 觉醒（evolve）仅战斗/法术/形态/幻境可携带；式神/协战不可
_EVOLVE_TYPES = ("战斗", "法术", "形态", "幻境")
# 协战专属可选布尔：双式神框（缺省不绘制、不写进 yaml）
_REINFORCE_FIELDS = ("duo_frame", "frame_variant")

_STATS_BY_TYPE = {
    "式神": ("power", "health"),
    "战斗": ("power+", "shield+"),
    "法术": ("power+", "health+"),  # 仅 evolve=true
    "形态": ("power", "health"),
    "幻境": ("durability",),
    "协战": (),
}
_SIGNED_STATS = ("power+", "shield+", "health+")
# 数值变色：每个 stat 字段可带 <field>_color 伴随字段（缺省白，不写进 yaml）；
# 红=debuff/受伤，绿=buff，紫=中毒（游戏内采样，见 render/badges.py STAT_COLORS）
STAT_VALUE_COLORS = ("red", "green", "purple")


_DATE_RE = re.compile(r"^\d{8}$")


def _validate_version_date(v) -> list[str]:
    """版本日期：可缺省/空串（保存时由 store 填当前系统日期）；
    否则须为合法 8 位数字 YYYYMMDD 日期。"""
    if v is None or v == "":
        return []
    if not isinstance(v, str) or not _DATE_RE.match(v):
        return ["字段 version_date：必须是 YYYYMMDD 格式（8 位数字）日期字符串（可留空）"]
    try:
        datetime.date.fromisoformat(v)
    except ValueError:
        return [f"字段 version_date：「{v}」不是合法日期"]
    return []


class SchemaError(Exception):
    """卡牌数据不合 schema；errors 为中文错误列表（每条指出字段名）。"""

    def __init__(self, errors: list[str]):
        self.errors = list(errors)
        super().__init__("\n".join(self.errors))


# ---------- 机制描述框（统一存 library/mechanisms/，可全局或归属项目/式神） ----------

MECH_FRAMES = ("invocation", "skill", "seal")  # 灵咒框 / 关键字框 / 加护蚀印框
MECH_BADGES = ("bless", "eclipse")             # 圆形角标（加护/蚀印），仅 seal 框可携带
_MECH_FIELDS = ("name", "frame", "text", "badge", "version_date", "chars_per_line",
                "inline_faction_style", "global", "project", "shikigami")


def validate_mechanism(data) -> list[str]:
    """机制数据白名单校验：返回中文错误列表（空列表 = 合法）；一次报全，不短路。"""
    if not isinstance(data, dict):
        return ["机制数据必须是 yaml 映射"]
    errors: list[str] = []
    if not isinstance(data.get("name"), str) or not data["name"].strip():
        errors.append("字段 name：必填且必须是非空字符串")
    frame = data.get("frame")
    if "frame" not in data:
        errors.append("缺少必填字段：frame")
    elif frame not in MECH_FRAMES:
        errors.append(f"字段 frame：非法机制框类型「{frame}」，"
                      f"须为 {'/'.join(MECH_FRAMES)} 之一")
    for key in data:
        if key not in _MECH_FIELDS:
            errors.append(f"字段 {key}：机制白名单之外的字段")
    is_global = data.get("global", True)
    if not isinstance(is_global, bool):
        errors.append("字段 global：必须是布尔值")
    for key in ("project", "shikigami"):
        if key in data and data[key] is not None and (
                not isinstance(data[key], str) or not data[key].strip()):
            errors.append(f"字段 {key}：必须是非空字符串")
    if is_global is True and ("project" in data or "shikigami" in data):
        errors.append("全局机制不得携带 project/shikigami 归属字段")
    elif is_global is False and not data.get("project"):
        errors.append("字段 project：非全局机制必须填写所属项目")
    if "text" in data and not isinstance(data["text"], str):
        errors.append("字段 text：必须是字符串")
    if "inline_faction_style" in data and (
            not _is_int(data["inline_faction_style"])
            or data["inline_faction_style"] not in FACTION_STYLES):
        errors.append(f"字段 inline_faction_style：内嵌派系样式必须是整数 "
                      f"{'/'.join(map(str, FACTION_STYLES))} 之一")
    if "chars_per_line" in data:
        value = data["chars_per_line"]
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            errors.append("字段 chars_per_line：必须是正整数")
    if "version_date" in data:
        errors += _validate_version_date(data["version_date"])
    if "badge" in data and data["badge"] is not None:
        if data["badge"] not in MECH_BADGES:
            errors.append(f"字段 badge：非法角标「{data['badge']}」，"
                          f"须为 {'/'.join(MECH_BADGES)} 之一")
        elif frame != "seal":
            errors.append("字段 badge：加护/蚀印角标仅加护蚀印框（seal）可携带")
    return errors


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v) -> bool:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    return isinstance(v, int) or math.isfinite(v)


def layout_numbers_valid(value) -> bool:
    """布局数值须有限且限幅，防止 NaN/Infinity 或异常尺寸进入渲染/写盘。"""
    if isinstance(value, bool):
        return True
    if isinstance(value, (int, float)):
        return _is_num(value) and abs(value) <= 8192
    if isinstance(value, (list, tuple)):
        return all(layout_numbers_valid(v) for v in value)
    if isinstance(value, dict):
        return all(layout_numbers_valid(v) for v in value.values())
    return True


def _allowed_fields(ctype: str) -> set[str]:
    allowed = set(_COMMON_FIELDS) | set(_MARK_FIELDS)
    allowed.add("layout")  # 单卡布局覆盖段（稀疏，渲染时合并覆盖该类型全局布局）
    allowed |= {f"{f}_color" for f in _STATS_BY_TYPE[ctype]}  # 数值变色伴随字段
    if ctype == "式神":
        allowed |= set(_SHIKIGAMI_ONLY) | set(_STATS_BY_TYPE["式神"])
        allowed |= set(_SHIKIGAMI_RENDER_FIELDS)
        allowed.add("frame_variant")  # 式神牌框同形态，支持四框品（无觉醒）
        allowed |= {"level", "faction_style", "shikigami", "special_type"}  # 有所属式神者为衍生物
    else:
        allowed |= set(_NON_SHIKIGAMI_FIELDS) | set(_STATS_BY_TYPE[ctype])
        if ctype == "幻境":
            allowed.add("portrait")
        allowed |= set(_ASSIST_FIELDS) if ctype == "协战" else {"shikigami"}
        if ctype != "协战":
            allowed.add("token")
        if ctype == "协战":
            allowed |= set(_REINFORCE_FIELDS)
        if ctype in _EVOLVE_TYPES:
            allowed.add("evolve")
            allowed.add("frame_variant")
            allowed.add("entity_shikigami")
            allowed.add("entity_art")
    return allowed


def validate_card(data) -> list[str]:
    """返回中文错误列表（空列表 = 合法）；一次报全，不短路。"""
    if not isinstance(data, dict):
        return ["卡牌数据必须是 yaml 映射"]
    errors: list[str] = []

    ctype = data.get("type")
    if "type" not in data:
        errors.append("缺少必填字段：type")
        return errors
    if ctype not in CARD_TYPES:
        errors.append(f"字段 type：非法卡牌类型「{ctype}」，须为 {'/'.join(CARD_TYPES)} 之一")
        return errors

    if not isinstance(data.get("name"), str) or not data["name"].strip():
        errors.append("字段 name：必填且必须是非空字符串")
    # id 可留空（缺省）：BWPro 按 id 取文件/卡图按 id 命名用；仅校验类型
    if "id" in data and not isinstance(data["id"], str):
        errors.append("字段 id：必须是字符串")
    if "version_date" in data:
        errors += _validate_version_date(data["version_date"])

    for key in data:
        if key != "artwork" and key not in _allowed_fields(ctype):
            errors.append(f"字段 {key}：类型「{ctype}」白名单之外的字段")

    if ctype == "式神":
        for field in _SHIKIGAMI_ONLY + _STATS_BY_TYPE["式神"]:
            if field not in data:
                errors.append(f"缺少必填字段：{field}")
        faction = data.get("faction")
        if "faction" in data and faction not in FACTIONS:
            errors.append(f"字段 faction：非法派系「{faction}」，须为 {'/'.join(FACTIONS)} 之一")
        if "faction_style" in data and (not _is_int(data["faction_style"])
                                        or data["faction_style"] not in FACTION_STYLES):
            errors.append(f"字段 faction_style：派系样式必须是整数 "
                          f"{'/'.join(map(str, FACTION_STYLES))} 之一")
        for field in ("shikigami", "special_type"):
            if field in data and not isinstance(data[field], str):
                errors.append(f"字段 {field}：必须是字符串")
    else:
        rarity = data.get("rarity")
        # rarity 可缺省：缺省 = 无稀有度（衍生牌口径，对齐 BWPro token 卡 rarity 须缺省）
        if "rarity" in data and rarity not in RARITIES:
            errors.append(f"字段 rarity：非法稀有度「{rarity}」，须为 {'/'.join(RARITIES)} 之一")
        if "evolve" in data and not isinstance(data["evolve"], bool):
            errors.append("字段 evolve：必须是布尔值（true/false）")
        if "token" in data and not isinstance(data["token"], bool):
            errors.append("字段 token：必须是布尔值（true/false）")
        if "duo_frame" in data and not isinstance(data["duo_frame"], bool):
            errors.append("字段 duo_frame：必须是布尔值（true/false）")
        if "frame_variant" in data and data["frame_variant"] not in FRAME_VARIANTS:
            errors.append(
                f"字段 frame_variant：非法框品「{data['frame_variant']}」，"
                f"须为 {'/'.join(FRAME_VARIANTS)} 之一")
        for field in ("shikigami", *_ASSIST_FIELDS, "special_type", "description",
                      "entity_shikigami"):
            if field in data and not isinstance(data[field], str):
                errors.append(f"字段 {field}：必须是字符串")
    if "level" in data and (not _is_int(data["level"]) or data["level"] not in LEVELS):
        errors.append(f"字段 level：等级必须是整数 {'/'.join(map(str, LEVELS))} 之一")
    if "level_color" in data and data["level_color"] not in LEVEL_COLORS:
        errors.append(f"字段 level_color：非法勾玉颜色「{data['level_color']}」，"
                      f"须为 {'/'.join(LEVEL_COLORS)} 之一")
    if "inline_faction_style" in data and (
            not _is_int(data["inline_faction_style"])
            or data["inline_faction_style"] not in FACTION_STYLES):
        errors.append(f"字段 inline_faction_style：内嵌派系样式必须是整数 "
                      f"{'/'.join(map(str, FACTION_STYLES))} 之一")
    if "text_layout" in data and data["text_layout"] not in TEXT_LAYOUT_MODES:
        errors.append(f"字段 text_layout：非法排版模式「{data['text_layout']}」，"
                      f"须为 {'/'.join(TEXT_LAYOUT_MODES)} 之一")
    if "text_font_size" in data and (
            not _is_int(data["text_font_size"]) or not 1 <= data["text_font_size"] <= 128):
        errors.append("字段 text_font_size：描述文本字号必须是 1–128 的整数")
    # 单卡布局覆盖段：形状校验（键名合法性由渲染层兜底）
    if "layout" in data:
        lay = data["layout"]
        if not isinstance(lay, dict):
            errors.append("字段 layout：必须是映射")
        else:
            for key, section in lay.items():
                if key not in ("elements", "text_regions"):
                    errors.append(f"字段 layout.{key}：未知键（只允许 elements/text_regions）")
                elif not isinstance(section, dict) or any(
                        not isinstance(item, dict) for item in section.values()):
                    errors.append(f"字段 layout.{key}：必须是「名称 → 键值映射」的映射")
            if not layout_numbers_valid(lay):
                errors.append("字段 layout：数值必须是有限且绝对值不超过 8192 的数字")
    for field in _STATS_BY_TYPE[ctype]:
        cfield = f"{field}_color"
        if cfield in data and data[cfield] not in STAT_VALUE_COLORS:
            errors.append(f"字段 {cfield}：非法数值颜色「{data[cfield]}」，"
                          f"须为 {'/'.join(STAT_VALUE_COLORS)} 之一")
    if ctype == "式神" and "description" in data and not isinstance(data["description"], str):
        errors.append("字段 description：必须是字符串")

    evolve = bool(data.get("evolve", False))
    for field in _STATS_BY_TYPE[ctype]:
        if field not in data:
            continue
        if ctype == "法术" and not evolve:
            errors.append(f"字段 {field}：仅觉醒法术牌（evolve: true）可携带数值")
            continue
        if not _is_int(data[field]):
            errors.append(f"字段 {field}：必须是整数")
        elif field not in _SIGNED_STATS and data[field] < 0:
            errors.append(f"字段 {field}：必须是非负整数")
        elif len(str(abs(data[field]))) > 10:
            errors.append(f"字段 {field}：数值位数不得超过 10 位")

    if "artwork" in data:
        errors += _validate_artwork(data["artwork"])
    if "portrait" in data:
        errors += _validate_transform(data["portrait"], "portrait",
                                      allow_field_options=data.get("type") == "幻境")
    if "entity_art" in data:
        errors += _validate_transform(data["entity_art"], "entity_art", allow_frame=False)
    return errors


def _validate_transform(t, field: str, allow_frame: bool = True,
                        allow_field_options: bool = False) -> list[str]:
    """小图变换：结构形状+数值类型，字段全可缺省；幻境另有组件开关与泛光样式。"""
    if not isinstance(t, dict):
        return [f"字段 {field}：必须是映射"]
    errors = []
    for key in ("offset_x", "offset_y", "rotate"):
        if key in t and not _is_num(t[key]):
            errors.append(f"字段 {field}.{key}：必须是数字")
        elif field == "entity_art" and key in t and abs(t[key]) > 4096:
            errors.append(f"字段 {field}.{key}：绝对值不得超过 4096")
    if "scale" in t and (not _is_num(t["scale"]) or t["scale"] <= 0):
        errors.append(f"字段 {field}.scale：必须是正数")
    allowed = ["offset_x", "offset_y", "scale", "rotate"]
    if allow_frame:
        allowed.append("frame")
    if allow_field_options:
        allowed += ["icon", "number", "glow"]
    for key in ("frame", "icon", "number"):
        if key in allowed and key in t and not isinstance(t[key], bool):
            errors.append(f"字段 {field}.{key}：必须是布尔值（true/false）")
    if "glow" in allowed and "glow" in t and not isinstance(t["glow"], bool):
        errors.append(f"字段 {field}.glow：必须是布尔值（true/false）")
    for key in t:
        if key not in allowed:
            errors.append(f"字段 {field}.{key}：未知字段")
    return errors


def _validate_artwork(artwork) -> list[str]:
    """渲染段宽松校验：只检查结构形状，不强制字段。"""
    if not isinstance(artwork, dict):
        return ["字段 artwork：必须是映射（如 artwork.images 图像列表）"]
    images = artwork.get("images")
    if images is None:
        return []
    if not isinstance(images, list):
        return ["字段 artwork.images：必须是图像列表"]
    errors: list[str] = []
    for i, item in enumerate(images):
        if not isinstance(item, dict):
            errors.append(f"字段 artwork.images[{i}]：必须是映射（path/offset_x/offset_y/scale）")
            continue
        if "path" in item and not isinstance(item["path"], str):
            errors.append(f"字段 artwork.images[{i}].path：必须是字符串")
        for field in ("offset_x", "offset_y", "rotate"):
            if field in item and not _is_num(item[field]):
                errors.append(f"字段 artwork.images[{i}].{field}：必须是数字")
        if "scale" in item and (not _is_num(item["scale"]) or item["scale"] <= 0):
            errors.append(f"字段 artwork.images[{i}].scale：必须是正数")
    return errors


_CARD_FIXED_DEFAULTS = {
    "frame_variant": "norm",
    "level_color": "yellow",
    "faction_style": 2,
    "inline_faction_style": 1,
}


def _prune_transform(data: dict, default_scale=1, default_path=None) -> None:
    for key in ("offset_x", "offset_y", "rotate"):
        if data.get(key) == 0:
            data.pop(key, None)
    if data.get("scale") == default_scale:
        data.pop("scale", None)
    if data.get("frame") is True:
        data.pop("frame", None)
    for key in ("icon", "number", "glow"):
        data.pop(key, None)
    if default_path is not None and data.get("path") == default_path:
        data.pop("path", None)


def prune_card_defaults(data: dict) -> dict:
    """返回只保留非固定默认渲染配置的副本，不删除卡牌内容或动态布局覆盖。"""
    data = copy.deepcopy(data)
    for field, default in _CARD_FIXED_DEFAULTS.items():
        if data.get(field) == default:
            data.pop(field, None)
    if data.get("text_layout") in ("smart", "wrap"):
        data.pop("text_layout", None)
    if data.get("text_layout") != "off":
        data.pop("text_font_size", None)
    for field in ("evolve", "duo_frame", "token"):
        if data.get(field) is False:
            data.pop(field, None)
    artwork = data.get("artwork")
    refs = artwork.get("images") if isinstance(artwork, dict) else None
    if isinstance(refs, list):
        default_path = f"{data.get('id') or data.get('name')}.png"
        for ref in refs:
            if isinstance(ref, dict):
                _prune_transform(ref, default_path=default_path)
        if not refs or (len(refs) == 1 and not refs[0]):
            data.pop("artwork", None)
    if isinstance(data.get("portrait"), dict):
        _prune_transform(data["portrait"], 2 if data.get("type") == "幻境" else 1)
        if not data["portrait"]:
            data.pop("portrait")
    if isinstance(data.get("entity_art"), dict):
        _prune_transform(data["entity_art"])
        if not data["entity_art"]:
            data.pop("entity_art")
    return data


def prune_mechanism_defaults(data: dict) -> dict:
    """机制固定默认值省略；chars_per_line 的显式值保留，缺省才是跟随布局。"""
    data = copy.deepcopy(data)
    if data.get("global") is True:
        data.pop("global", None)
    if data.get("inline_faction_style") == 1:
        data.pop("inline_faction_style", None)
    if data.get("badge") in (None, ""):
        data.pop("badge", None)
    return data
