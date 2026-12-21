"""文本层：矩形文本区排版（自动换行、逐行居中、字号递减适配、掩膜墨迹避让、关键字异色、内嵌图标）。

卡牌可选 smart/off（旧 wrap 为 smart 兼容别名）：smart 独立开头纯关键字短句，强制分段内动态规划换行；
全局优先最大字号，字号逐号递减、不使用二分，20/16/12 及以下分别要求至少 4/5/6 行；同字号先选最少行数，再比较语义断行、断行美观与实际上下留白；
DP 在同质量候选中从首行起逐行优先不拆领域词、完整子句边界和较大实际行宽，再比较后续行；完全相同则沿用每行尽量填满的贪心路径。
相邻行实际可见宽度比低于 0.5 时局部双向移动内容；达标候选优先子句标点边界和最少移动，其余行、字号、行数及强制分段不变，不修改布局。
所有行必须居中；最终按文字与角标各自实际非透明像素检测遮挡，不使用行矩形或组件矩形判定。
默认竖直位置不可行时，上移可行解优先于缩宽；常规候选均不可行时才额外搜索缩宽方案。off 仅显式分行，可指定字号。
所有公开排版入口至少保留 4px 四边内边距。
描述行间空白随实际字号取字高的 1/3；换行与水平居中按整行文字掩膜的最紧边界测宽，
段内 advance/字距保持不变。

关键字高亮：描述文本中 [[关键字]] 用双英文方括号标记（v1.2.1 起；单 [ ] 为字面字符），
括号不绘制、内容按框品异色（FRAME_KEYWORD_FILL）。从左往右匹配（'[[' 配其后
最近 ']]'），未匹配的括号按字面文本显示（v1.3.0 起不再报错）；高亮内部不再
解析新的 '[['，# 图标照常解析（异色对图标无效果）。

内嵌图标（v1.3.0）：`#<两位拼音首字母>` 在行内绘制为小图标（如 #ll → 力量），
记号本身不进入输出；图标高度=字号×icon_scale（desc 文本区布局字段，缺省 1.0，
按类型与框品独立），内嵌前预处理为 alpha bbox 外接的最紧方形 box（内容居中、占位
恒为正方形）、竖直中心对齐行中心；图标宽度计入换行与
逐行居中（随字号递减一同缩小）。图标与相邻文字之间自动加八分之一宽空格（0.125em）；
图标处于行首/行尾时该侧无空格（空格只存在于同一行内的文字-图标相邻处，
图标与图标相邻不加）。
'#' 后跟两个英文字母才视为图标代码：未知代码 ValueError；其余 '#' 为字面字符。
派系图标按条目 inline_faction_style 使用 _1/_2/_3（缺省 _1，icon_variant 不改变派系样式），
按 alpha>0 非透明矩形裁剪，再居中透明补方，保留抗锯齿淡边缘。
"""

import re
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFont

from bwpdiy.render.assets import AssetLibrary
from bwpdiy.render.geometry import clamp_span_by_mask, mask_row_runs
from bwpdiy.render.semantic import DEFAULT_LEXICON, SemanticLexicon

# 文字颜色按框品（取色来源见 T1 资产报告：文字位图不透明像素主色）：
# name 卡名 / footer 脚注 / desc 描述
FRAME_TEXT_FILL = {
    "norm": {"name": (61, 68, 75, 255), "footer": (61, 68, 75, 255),
             "desc": (92, 112, 126, 255)},
    "blue": {"name": (233, 244, 254, 255), "footer": (201, 218, 238, 255),
             "desc": (202, 219, 239, 255)},
    "black": {"name": (187, 175, 151, 255), "footer": (187, 169, 129, 255),
              "desc": (218, 194, 146, 255)},
    "red": {"name": (251, 234, 237, 255), "footer": (217, 161, 170, 255),
            "desc": (238, 206, 209, 255)},
}

# 关键字异色按框品（norm 取色自官方卡面关键字样本：金棕；其余框品取同族高对比色）
FRAME_KEYWORD_FILL = {
    "norm": (176, 132, 66, 255),
    "blue": (216, 168, 74, 255),
    "black": (242, 158, 46, 255),
    "red": (204, 128, 52, 255),
}

TEXT_FILL = FRAME_TEXT_FILL["norm"]["desc"]
KEYWORD_FILL = FRAME_KEYWORD_FILL["norm"]

# 内嵌图标代码（两位拼音首字母，不区分大小写）→ assets/icons/<name>.png
ICON_CODES = {
    "ll": "power",          # 力量
    "sm": "health",         # 生命
    "hj": "shield",         # 护甲
    "pj": "fragile",        # 破甲
    "nl": "energy",         # 能量
    "nj": "intensity",      # 耐久（幻境）
    "zl": "combat_power",   # 战力
    "fl": "weak",           # 乏力
    "sj": "bounty",         # 赏金
    "hl": "faction_red",    # 红莲
    "cy": "faction_green",  # 苍叶
    "ql": "faction_blue",   # 青岚
    "zy": "faction_purple", # 紫岩
}

_ICON_RE = re.compile(r"#([A-Za-z]{2})")


def parse_keyword_segments(text: str) -> list[tuple[str, bool]]:
    """解析 [[关键字]] 双括号标记 → [(文本段, 是否关键字)]；标记本身不进入输出。

    从左往右匹配：'[[' 配其后最近的 ']]'，内容为关键字（内部不再解析新的
    '[['——字面进入关键字内容；# 图标照常解析，但异色对图标无实际效果）。
    未匹配的括号一律按字面文本显示：'[[' 无闭合、']]' 无配对、'[[]]' 空内容；
    单 [ ] 为字面字符。
    """
    segs: list[tuple[str, bool]] = []
    plain = ""
    i = 0
    while i < len(text):
        pair = text[i:i + 2]
        if pair == "[[":
            end = text.find("]]", i + 2)
            if end == -1 or end == i + 2:  # 未闭合或空内容：按字面文本
                plain += "[["
                i += 2
                continue
            if plain:
                segs.append((plain, False))
                plain = ""
            segs.append((text[i + 2:end], True))
            i = end + 2
        elif pair == "]]":
            plain += "]]"  # 无配对闭标记：按字面文本
            i += 2
        else:
            plain += text[i]
            i += 1
    if plain:
        segs.append((plain, False))
    return segs


def parse_items(text: str) -> list[tuple[str, str, bool]]:
    """解析 [[关键字]] 与 #xx 内嵌图标 → [(kind, value, kw)]。

    kind ∈ "char"（单字符）/ "icon"（图标代码）；kw = 是否在关键字段内。
    排版宽度按可见内容计（图标按缩放后宽度），标记本身不进入输出。
    '#' 后两个英文字母查 ICON_CODES（不区分大小写），未知代码 ValueError；
    括号不配对不报错（parse_keyword_segments 已按字面文本处理）。
    """
    items: list[tuple[str, str, bool]] = []
    for seg, kw in parse_keyword_segments(text):
        pos = 0
        for m in _ICON_RE.finditer(seg):
            items.extend(("char", ch, kw) for ch in seg[pos:m.start()])
            code = m.group(1).lower()
            if code not in ICON_CODES:
                raise ValueError(f"描述文本图标代码未知: '#{m.group(1)}'")
            items.append(("icon", code, kw))
            pos = m.end()
        items.extend(("char", ch, kw) for ch in seg[pos:])
    return items


def _plain(items: list[tuple[str, str, bool]]) -> str:
    """item 列表 → 纯文本（图标项不计）。"""
    return "".join(v for k, v, _ in items if k == "char")


def _icon_image(code: str, lib: AssetLibrary, icon_variant: str | None,
                inline_faction_style: int = 1) -> Image.Image:
    """普通图标按 alpha≥128 碰撞轮廓紧致裁剪，再透明扩展为最紧方形 box；
    派系图标按 alpha>0 非透明矩形裁剪并居中补方，保留抗锯齿淡边缘。"""
    stem = ICON_CODES[code]
    is_faction = stem.startswith("faction_")
    if is_faction:
        if (isinstance(inline_faction_style, bool)
                or inline_faction_style not in (1, 2, 3)):
            raise ValueError("inline_faction_style 必须是 1、2 或 3")
        stem = f"{stem}_{inline_faction_style}"
    img = lib.icon(stem)
    alpha = img.getchannel("A")
    bbox = alpha.getbbox() if is_faction else alpha.point(lambda v: 255 if v >= 128 else 0).getbbox()
    if bbox:
        img = img.crop(bbox)
    side = max(img.width, img.height)
    if img.width != img.height:
        square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        square.alpha_composite(img, ((side - img.width) // 2, (side - img.height) // 2))
        img = square
    return img


def _icon_size(code: str, height: int, lib: AssetLibrary,
               icon_variant: str | None, scale: float = 1.0,
               inline_faction_style: int = 1) -> tuple[int, int]:
    """图标缩放目标尺寸：高=字号×scale（icon_scale 布局字段，缺省 1.0）；
    源图已预处理为方形，宽=高。"""
    h = max(1, round(height * scale))
    return h, h


def _icon_widths(items: list[tuple[str, str, bool]], font: ImageFont.FreeTypeFont,
                 lib: AssetLibrary, icon_variant: str | None,
                 scale: float = 1.0, inline_faction_style: int = 1) -> dict[str, int]:
    return {v: _icon_size(v, font.size, lib, icon_variant, scale, inline_faction_style)[0]
            for k, v, _ in items if k == "icon"}


_ICON_GAP_EM = 0.125  # 图标与同行相邻文字之间的八分之一宽空格（em 计）


@lru_cache(maxsize=4096)
def _text_ink_bbox(font: ImageFont.FreeTypeFont, text: str):
    return font.getmask(text).getbbox()


def _line_metrics(line: list[tuple[str, str, bool]], font: ImageFont.FreeTypeFont,
                  icon_w: dict[str, int]) -> tuple[float, float]:
    if all(kind == "char" for kind, _, _ in line):
        return _plain_line_metrics(font, "".join(value for _, value, _ in line))
    return _cached_line_metrics(tuple(line), font, tuple(sorted(icon_w.items())))


@lru_cache(maxsize=32768)
def _plain_line_metrics(font: ImageFont.FreeTypeFont, text: str) -> tuple[float, float]:
    bbox = _text_ink_bbox(font, text)
    return (float(bbox[0]), float(bbox[2])) if bbox else (0.0, 0.0)


@lru_cache(maxsize=8192)
def _cached_line_metrics(line: tuple[tuple[str, str, bool], ...],
                         font: ImageFont.FreeTypeFont,
                         icon_widths: tuple[tuple[str, int], ...]) -> tuple[float, float]:
    """整行可见内容的水平紧边界，坐标相对于排版原点。

    字符段仍按 getlength 推进以保留字距与段内位置，但行首/行尾字框空白不计入
    可见宽度；图标按缩放后的方形占位计入，文字-图标间隙规则不变。
    """
    icon_w = dict(icon_widths)
    spans = []
    x, run, prev = 0.0, "", None
    gap = font.size * _ICON_GAP_EM

    def flush():
        nonlocal x, run
        if run:
            bbox = _text_ink_bbox(font, run)
            if bbox:
                spans.append((x + bbox[0], x + bbox[2]))
            x += font.getlength(run)
            run = ""

    for kind, v, _ in line:
        if kind == "icon":
            flush()
            if prev == "char":
                x += gap
            spans.append((x, x + icon_w[v]))
            x += icon_w[v]
        else:
            if prev == "icon":
                x += gap
            run += v
        prev = kind
    flush()
    if not spans:
        return 0.0, 0.0
    return min(left for left, _ in spans), max(right for _, right in spans)


def _line_width(line: list[tuple[str, str, bool]], font: ImageFont.FreeTypeFont,
                icon_w: dict[str, int]) -> float:
    left, right = _line_metrics(line, font, icon_w)
    return right - left


_NO_LINE_START = set("，。！？；：、,.!?;:%）】》〉」』〕〗〙﹚﹜﹞”’)]}…")
_NO_LINE_END = set("≥≤<>±=+−-×÷（【《〈「『〔〖〘([{［｛“‘\"'＂＇")


def _carry_last_unit(current, item):
    """把行尾最后一个可见单元及其后的闭合标点一起借到下一行。"""
    cut = len(current)
    while cut and current[cut - 1][0] == "char" and current[cut - 1][1] in _NO_LINE_START:
        cut -= 1
    if cut:
        cut -= 1
    if cut == 0:
        return None
    return current[:cut], current[cut:] + [item]


def _carry_for_punctuation(current, item):
    if not (item[0] == "char" and item[1] in _NO_LINE_START):
        return None
    return _carry_last_unit(current, item)


def _carry_for_aesthetic(current, item):
    """先避让行首/行尾标点，再保持高亮完整，最后避免图标作行首。"""
    carried = _carry_for_punctuation(current, item)
    if carried is not None:
        return carried
    if current[-1][0] == "char" and current[-1][1] in _NO_LINE_END:
        if len(current) > 1:
            return current[:-1], current[-1:] + [item]
        return None
    if current[-1][2] and item[2]:
        cut = len(current)
        while cut and current[cut - 1][2]:
            cut -= 1
        if cut:
            return current[:cut], current[cut:] + [item]
        return None
    if item[0] == "icon" and current[-1][0] == "char":
        carried = _carry_last_unit(current, item)
        if carried is not None:
            remaining, moved = carried
            if not (remaining and remaining[-1][2] and moved[0][2]):
                return remaining, moved
    return None


def _break_penalties(lines):
    """自动行边界的美观罚项，元组顺序即优先级；lines 为 item 行列表。"""
    closing_starts = sum(
        bool(line and line[0][0] == "char" and line[0][1] in _NO_LINE_START)
        for line in lines[1:]
    )
    symbol_ends = sum(
        bool(line and line[-1][0] == "char" and line[-1][1] in _NO_LINE_END)
        for line in lines[:-1]
    )
    split_highlights = sum(
        bool(left[-1][2] and right[0][2]
             and not (right[0][0] == "char" and right[0][1] in _NO_LINE_END))
        for left, right in zip(lines, lines[1:]) if left and right
    )
    icon_starts = sum(bool(line and line[0][0] == "icon") for line in lines[1:])
    return closing_starts, symbol_ends, split_highlights, icon_starts


def _normalize_newlines(text: str) -> str:
    """连续 \n 合并为一个换行（显式 \n 是强制断行，但不产生空行）。"""
    return re.sub(r"\n+", "\n", text)


TEXT_LAYOUT_MODES = ("smart", "wrap", "off")
_LEADING_KEYWORDS = frozenset({
    "贯通", "连击", "吸血", "暴击", "不屈", "远程", "直击", "先攻",
    "追猎", "必杀", "屏障", "帷幕", "迅捷", "昂扬", "瞬发", "唯一",
    "弹回", "疾速", "替身", "坚毅",
    "不消耗鬼火", "气绝时可用", "仅气绝时可用",
})
_CONDITION_LABELS = ("条件：", "增强：", "响应：", "觉醒：")
_AUTO_BREAK_MIN_FILL = 0.35


def _split_paragraphs(items):
    """按显式换行与内部断点拆段；separators[i] 是第 i 段之后的断点类型。"""
    paragraphs = [[]]
    separators = []
    for item in items:
        if item[0] == "break" or (item[0] == "char" and item[1] == "\n"):
            separators.append(item[1] if item[0] == "break" else "explicit")
            paragraphs.append([])
        else:
            paragraphs[-1].append(item)
    return paragraphs, separators


def _separate_leading_keywords(items):
    """仅处理开头完整、纯能力的句号短句；返回本次渲染用 items 与首行标记。"""
    period = next((i for i, item in enumerate(items)
                   if item[0] == "char" and item[1] == "。"), None)
    if period is None or any(item[0] != "char" or item[1] == "\n"
                             for item in items[:period]):
        return items, False
    visible = "".join(item[1] for item in items[:period])
    if not all(part in _LEADING_KEYWORDS for part in re.split(r"[，、,]", visible)):
        return items, False
    head = list(items[:period])  # 只隐藏首行末尾句号，不改原始输入
    rest = list(items[period + 1:])
    if rest and not (rest[0][0] == "char" and rest[0][1] == "\n"):
        rest.insert(0, ("break", "keyword", False))
    return head + rest, True


def _conditional_breakpoints(items):
    points = []
    for i in range(1, len(items)):
        previous = items[i - 1]
        if previous[0] == "break" or (previous[0] == "char" and previous[1] == "\n"):
            continue
        for label in _CONDITION_LABELS:
            end = i + len(label)
            if all(item[0] == "char" for item in items[i:end]) and "".join(
                    item[1] for item in items[i:end]) == label:
                points.append(i)
                break
        if len(points) == 4:
            break
    return points


def _starts_with_closing_punctuation(item):
    return item[0] == "char" and item[1] in _NO_LINE_START


def _wrap_path_score(lines, semantic_breaks, aesthetic, word_splits=0,
                     line_priorities=()):
    penalties = _break_penalties(lines) if aesthetic else (0, 0, 0, 0)
    return -semantic_breaks, *penalties, line_priorities, word_splits


def _wrap_paragraph_greedy(paragraph, start_y, span_at, lh, y_bottom, font, icon_w,
                           aesthetic):
    """保留旧贪心路径，供动态规划同质量结果优先沿用。"""
    def wrap(improve):
        lines, current, y = [], [], start_y
        for item in paragraph:
            trial = current + [item]
            span = span_at(y)
            width = (span[1] - span[0]) if span else 0.0
            if current and _line_width(trial, font, icon_w) > width:
                if span is None:
                    return None
                carried = _carry_for_aesthetic(current, item) if improve else None
                if carried is None:
                    carried = _carry_for_punctuation(current, item)
                remaining, current = carried if carried is not None else (current, [item])
                lines.append(remaining)
                y += lh
                if y + lh / 2 > y_bottom:
                    return None
                if carried is not None:
                    new_span = span_at(y)
                    if (new_span is None or _line_width(current, font, icon_w)
                            > new_span[1] - new_span[0]):
                        return None
            else:
                current = trial
        if current or not lines:
            if y + lh / 2 > y_bottom or span_at(y) is None:
                return None
            lines.append(current)
        return lines

    lines = wrap(False)
    if lines is not None and aesthetic and any(_break_penalties(lines)):
        improved = wrap(True)
        if (improved is not None and len(improved) <= len(lines)
                and _break_penalties(improved) < _break_penalties(lines)):
            lines = improved
    return lines


def _wrap_paragraph_dp(paragraph, start_y, span_at, lh, y_bottom, font, icon_w,
                       semantic_points=frozenset(), aesthetic=False, width_cache=None,
                       lexicon=DEFAULT_LEXICON):
    """逐行容量可变化时搜索最少行数；状态为 (下一 item, 已用行数)。"""
    legacy = _wrap_paragraph_greedy(
        paragraph, start_y, span_at, lh, y_bottom, font, icon_w, aesthetic)
    if legacy is not None:
        for index, line in enumerate(legacy):
            span = span_at(start_y + index * lh)
            if span is None or _line_width(line, font, icon_w) > span[1] - span[0]:
                legacy = None
                break
    if not paragraph or (legacy is not None and len(legacy) == 1):
        return legacy
    word_points = (lexicon.split_points(paragraph)
                   if aesthetic and lexicon is not None else frozenset())
    legacy_words = (lexicon.count_line_splits(legacy)
                    if aesthetic and lexicon is not None and legacy is not None else 0)
    line_slots = max(1, int((y_bottom - start_y + lh / 2) / lh + 1e-6))
    if not semantic_points and legacy_words == 0:
        spans = {span_at(start_y + index * lh) for index in range(line_slots)}
        if len(spans) == 1:
            return legacy
    widths = width_cache if width_cache is not None else {}

    def line_width(start, end):
        key = (start, end)
        if key not in widths:
            widths[key] = _line_width(paragraph[start:end], font, icon_w)
        return widths[key]

    states = {(0, 0): ((), 0, 0, 0, 0, 0, (), (0, 0, 0, 0, (), 0))}
    max_lines = len(legacy) if legacy is not None else line_slots
    for line_count in range(max_lines):
        for start in range(len(paragraph)):
            current = states.get((start, line_count))
            if current is None:
                continue
            path, semantic_breaks, symbol, split, icons, words, priorities, _ = current
            y = start_y + line_count * lh
            if y + lh / 2 > y_bottom:
                continue
            span = span_at(y)
            if span is None:
                continue
            for end in range(start + 1, len(paragraph) + 1):
                width = line_width(start, end)
                if width > span[1] - span[0]:
                    break
                if end < len(paragraph) and _starts_with_closing_punctuation(paragraph[end]):
                    continue
                semantic = (end in semantic_points and (
                    line_count > 0 or width
                    >= _AUTO_BREAK_MIN_FILL * (span[1] - span[0])))
                symbol_add = split_add = icon_add = 0
                if path and aesthetic:
                    previous = paragraph[path[-1][1] - 1]
                    following = paragraph[start]
                    symbol_add = previous[0] == "char" and previous[1] in _NO_LINE_END
                    split_add = (previous[2] and following[2]
                                 and not (following[0] == "char" and following[1] in _NO_LINE_END))
                    icon_add = following[0] == "icon"
                word_add = bool(path and start in word_points)
                next_path = path + ((start, end),)
                next_priorities = priorities + ((
                    end < len(paragraph) and end in word_points,
                    not (paragraph[end - 1][0] == "char"
                         and paragraph[end - 1][1] in "，。！？；："),
                    -width),)
                score = (-(semantic_breaks + semantic), symbol + symbol_add,
                         split + split_add, icons + icon_add,
                         next_priorities, words + word_add)
                next_state = (
                    next_path, semantic_breaks + semantic,
                    symbol + symbol_add, split + split_add, icons + icon_add,
                    words + word_add, next_priorities, score,
                )
                key = (end, line_count + 1)
                previous = states.get(key)
                if previous is None or score < previous[-1]:
                    states[key] = next_state
    complete = [(line_count, state) for (end, line_count), state in states.items()
                if end == len(paragraph) and line_count]
    if not complete:
        return legacy
    _, best_state = min(complete, key=lambda item: (item[0], item[1][-1]))
    path, semantic_breaks = best_state[:2]
    lines = [paragraph[start:end] for start, end in path]
    if legacy is not None and len(legacy) == len(lines):
        legacy_path, offset = [], 0
        for line in legacy:
            legacy_path.append((offset, offset + len(line)))
            offset += len(line)
        legacy_semantic = sum(
            end in semantic_points and (
                index > 0 or line_width(start, end)
                >= _AUTO_BREAK_MIN_FILL * (span_at(start_y + index * lh)[1]
                                           - span_at(start_y + index * lh)[0]))
            for index, (start, end) in enumerate(legacy_path[:-1]))
        legacy_priorities = tuple(
            (end < len(paragraph) and end in word_points,
             not (paragraph[end - 1][0] == "char"
                  and paragraph[end - 1][1] in "，。！？；："),
             -line_width(start, end))
            for start, end in legacy_path)
        legacy_score = _wrap_path_score(
            legacy, legacy_semantic, aesthetic, legacy_words, legacy_priorities)
        dp_score = _wrap_path_score(
            lines, semantic_breaks, aesthetic, best_state[5], best_state[6])
        if legacy_score <= dp_score:
            lines = legacy
    return lines


def _line_height(font: ImageFont.FreeTypeFont, gap: float | None = None) -> float:
    box = font.getbbox("国Ag")
    glyph_height = box[3] - box[1]
    return glyph_height + (glyph_height / 3 if gap is None else gap)


def _layout_at_size(items: list[tuple[str, str, bool]], font: ImageFont.FreeTypeFont,
                    region: dict, wrap: bool,
                    row_runs: dict | None = None, dy: float = 0,
                    lib: AssetLibrary | None = None, icon_variant: str | None = None,
                    inline_faction_style: int = 1, aesthetic: bool = False,
                    wrap_cache: dict | None = None, allow_shift: bool = False,
                    lexicon=DEFAULT_LEXICON):
    """按给定字号在矩形区内排版，成功返回 [(行 item 列表, cx, cy)]，失败返回 None。

    文本块（行数 × 行高）在区域内水平逐行居中、竖直整体居中：
    先定字号与行数，再把文本块中心对齐居中锚点。居中锚点 =
    区域中心 + `center_offset`（缺省 [0,0]，per-type 键）- 临时上移 dy
    （_fit 的自适应尝试用，见 _fit）；区域边界与行宽不变。
    行可用宽度按掩膜墨迹（row_runs）逐行收窄，间距字段 obstacle_gap（缺省 4）。
    allow_shift 仅供 _fit 的无解预检使用，最终排版与输出始终逐行居中。
    内部 auto 断点要求单行前缀至少占可用宽度 35%；多行前缀、keyword/显式断行不受此限。
    """
    cx, cy = region["center"]
    ox, oy = region.get("center_offset", [0, 0])
    acx, acy = cx + ox, cy + oy - dy  # 居中锚点（dy=自适应临时上移量）
    half_w, half_h = region["width"] / 2, region["height"] / 2
    y_top, y_bottom = cy - half_h, cy + half_h
    lh = _line_height(font, region.get("_line_gap"))
    gap = region.get("obstacle_gap", 4)
    icon_scale = region.get("icon_scale", 1.0)  # 内嵌图标相对文字大小（高=字号×scale）
    icon_w = (_icon_widths(items, font, lib, icon_variant, icon_scale, inline_faction_style)
              if lib is not None else {})

    @lru_cache(maxsize=None)
    def span_at(y: float):
        span = (cx - half_w, cx + half_w)
        if row_runs:
            span = clamp_span_by_mask(span, y, lh / 2, row_runs, gap)
        return span

    def centered_cx(t: list, y: float) -> float:
        if not allow_shift:
            return acx
        span = span_at(y)
        if span is None:
            return acx
        half = _line_width(t, font, icon_w) / 2
        return min(max(acx, span[0] + half), span[1] - half)

    if not wrap:
        span = span_at(acy)
        if span is None or _line_width(items, font, icon_w) > span[1] - span[0]:
            return None
        return [(items, centered_cx(items, acy), acy)]

    paragraphs, _ = _split_paragraphs(items)

    def wrap_from(y: float):
        """逐强制分段搜索最少行数；排不下（出底界/被封死）返回 None。"""
        start_y = y
        if wrap_cache is not None and start_y in wrap_cache:
            return wrap_cache[start_y]
        lines: list[list] = []
        for index, paragraph in enumerate(paragraphs):
            if not paragraph and index == len(paragraphs) - 1:
                continue
            semantic_points = (frozenset(_conditional_breakpoints(paragraph))
                               if aesthetic else frozenset())
            segment = _wrap_paragraph_dp(
                paragraph, y, span_at, lh, y_bottom, font, icon_w,
                semantic_points=semantic_points, aesthetic=aesthetic,
                width_cache=(wrap_cache.setdefault(("widths", index), {})
                             if wrap_cache is not None else None), lexicon=lexicon)
            if segment is None:
                if wrap_cache is not None:
                    wrap_cache[start_y] = None
                return None
            lines.extend(segment)
            y += len(segment) * lh
        if wrap_cache is not None:
            wrap_cache[start_y] = lines
        return lines

    # 先自上而下排版定行数，再按行数竖直居中重排；居中改变了各行 y 带的
    # 可用宽度，行数可能变化，迭代至行数稳定（计数重复 = 震荡，失败兜底）。
    line_texts = wrap_from(y_top + lh / 2)
    if not line_texts:
        return None
    seen = set()
    n = len(line_texts)
    while n not in seen:
        seen.add(n)
        y0 = acy - n * lh / 2 + lh / 2
        # 文本块须整体落在区域内（锚点偏移可能把块推出界；换行推进只检查中间行）
        if y0 - lh / 2 < y_top - 1e-6 or acy + n * lh / 2 > y_bottom + 1e-6:
            return None
        recentered = wrap_from(y0)
        if recentered is not None and len(recentered) == n:
            return [(t, centered_cx(t, y0 + i * lh),
                     y0 + i * lh) for i, t in enumerate(recentered)]
        # 顶部起排的最少行数居中后可能被封死；继续尝试多一行的居中布局。
        n = n + 1 if recentered is None else len(recentered)
    return None


def _line_vertical_bounds(line, cy, font, lib, icon_scale,
                          icon_variant, inline_faction_style):
    bounds, run = [], ""

    def flush():
        nonlocal run
        if run:
            box = font.getbbox(run, anchor="lm")
            if box:
                bounds.append((cy + box[1], cy + box[3]))
            run = ""

    for kind, value, _ in line:
        if kind == "icon":
            flush()
            _, height = _icon_size(value, font.size, lib, icon_variant, icon_scale,
                                   inline_faction_style)
            bounds.append((cy - height / 2, cy + height / 2))
        else:
            run += value
    flush()
    if not bounds:
        return None
    return min(top for top, _ in bounds), max(bottom for _, bottom in bounds)


def _vertical_padding_delta(lines, font, region, lib,
                            icon_variant, inline_faction_style):
    """首末行实际墨迹到文本区内上下边界的距离差。"""
    icon_scale = region.get("icon_scale", 1.0)
    first = _line_vertical_bounds(lines[0][0], lines[0][2], font, lib, icon_scale,
                                  icon_variant, inline_faction_style)
    last = _line_vertical_bounds(lines[-1][0], lines[-1][2], font, lib, icon_scale,
                                 icon_variant, inline_faction_style)
    if first is None or last is None:
        return 0.0
    cy, half_h = region["center"][1], region["height"] / 2
    top_padding = first[0] - (cy - half_h)
    bottom_padding = (cy + half_h) - last[1]
    return abs(top_padding - bottom_padding)


def _candidate_score(lines, font, region, lib, icon_variant, inline_faction_style,
                     keyword_first, candidate_index, lexicon=DEFAULT_LEXICON):
    """同字号/锚点下：少行、语义与断行美观、上下留白优先，再比较行宽均衡。"""
    scored = lines[1:] if keyword_first and len(lines) > 1 else lines
    all_items = [item for line, _, _ in scored for item in line]
    icon_scale = region.get("icon_scale", 1.0)
    icon_w = _icon_widths(all_items, font, lib, icon_variant, icon_scale,
                          inline_faction_style)
    widths = [_line_width(line, font, icon_w) for line, _, _ in scored]
    mean = sum(widths) / len(widths) if widths else 0.0
    imbalance = sum((width - mean) ** 2 for width in widths)
    plain_lines = [line for line, _, _ in lines]
    penalties = _break_penalties(plain_lines)
    word_splits = lexicon.count_line_splits(plain_lines) if lexicon is not None else 0
    semantic_breaks = sum(
        any(_plain(line).startswith(label) for label in _CONDITION_LABELS)
        for line, _, _ in scored[1:])
    vertical_delta = _vertical_padding_delta(
        lines, font, region, lib, icon_variant, inline_faction_style)
    return (len(lines), -semantic_breaks, *penalties, word_splits,
            vertical_delta, imbalance, candidate_index)


def _minimum_line_count(size: int) -> int:
    """小字号仅在内容需要足够行数时使用，避免为压缩行数而把文字缩得过小。"""
    if size <= 12:
        return 6
    if size <= 16:
        return 5
    if size <= 20:
        return 4
    return 1


def _lines_collide_with_obstacle(lines, font, region, lib, icon_variant,
                                 inline_faction_style, obstacle_mask):
    icon_scale = region.get("icon_scale", 1.0)
    obstacle_box = obstacle_mask.getbbox()
    if obstacle_box is None:
        return False
    candidates = []
    for line, cx, cy in lines:
        icon_w = _icon_widths(line, font, lib, icon_variant, icon_scale,
                              inline_faction_style)
        left, right = _line_metrics(line, font, icon_w)
        vertical = _line_vertical_bounds(line, cy, font, lib, icon_scale,
                                         icon_variant, inline_faction_style)
        if vertical is None:
            continue
        x = cx - (left + right) / 2
        box = (int(x + left) - 1, int(vertical[0]) - 1,
               int(x + right) + 1, int(vertical[1]) + 1)
        if (box[2] <= obstacle_box[0] or box[0] >= obstacle_box[2]
                or box[3] <= obstacle_box[1] or box[1] >= obstacle_box[3]):
            continue
        if obstacle_mask.crop(box).getextrema()[0] > 0:
            return True
        candidates.append((line, cx, cy))
    if not candidates:
        return False
    layer = Image.new("RGBA", obstacle_mask.size, (0, 0, 0, 0))
    for line, cx, cy in candidates:
        _draw_styled_line(layer, line, cx, cy, font, (255, 255, 255, 255),
                          (255, 255, 255, 255), lib, icon_variant, icon_scale,
                          inline_faction_style)
    return ImageChops.multiply(
        layer.getchannel("A"), obstacle_mask).getbbox() is not None


def _fit(items: list[tuple[str, str, bool]], region: dict, lib: AssetLibrary,
         row_runs: dict | None, icon_variant: str | None = None,
         inline_faction_style: int = 1, text_layout: str = "smart",
         obstacle_mask: Image.Image | None = None, semantic_terms=None):
    """字号尽可能大优先；同字号先比较行数，再比较语义与断行美观，小字号另设最低行数。"""
    if not items:
        return None
    lexicon = DEFAULT_LEXICON if semantic_terms is None else SemanticLexicon(semantic_terms)
    if text_layout == "smart":
        items, keyword_first = _separate_leading_keywords(items)
    else:
        keyword_first = False
    candidates = [(items, keyword_first, 0)]
    max_size, min_size = region["font_range"]
    acx = region["center"][0] + region.get("center_offset", [0, 0])[0]

    collision_cache = {}

    def best_at_size(size, target_region=region, minimum_lines=1, include_shift=False,
                     pixel_path=True, probe_shift=False, use_semantics=True):
        active_lexicon = lexicon if use_semantics else None
        font = lib.font(target_region["font"], size)
        lh = _line_height(font, target_region.get("_line_gap"))
        max_dy = int(lh / 2) if row_runs else 0

        def valid_centers(lines):
            return probe_shift or all(abs(line_cx - acx) < 1e-6 for _, line_cx, _ in lines)

        best = None
        wrap_caches = {True: {}, False: {}}
        run_options = ((row_runs,) if probe_shift else
                       (row_runs, None) if row_runs and pixel_path
                       else (row_runs,) if row_runs else (None,))
        for dy in range(0, max_dy + 1):
            choices = []
            seen = set()
            for active_runs in run_options:
                for candidate, keyword_first, index in candidates:
                    lines = _layout_at_size(
                        candidate, font, target_region, target_region["wrap"], active_runs,
                        dy=dy, lib=lib, icon_variant=icon_variant,
                        inline_faction_style=inline_faction_style,
                        aesthetic=text_layout == "smart",
                        wrap_cache=wrap_caches[active_runs is not None],
                        allow_shift=probe_shift, lexicon=active_lexicon)
                    if (lines is None or len(lines) < minimum_lines
                            or not valid_centers(lines)):
                        continue
                    layout_key = tuple((tuple(line), cx, cy) for line, cx, cy in lines)
                    if layout_key in seen:
                        continue
                    seen.add(layout_key)
                    needs_pixel_check = not probe_shift and obstacle_mask is not None
                    if needs_pixel_check:
                        collision_key = (font, layout_key, icon_variant, inline_faction_style,
                                         target_region.get("icon_scale", 1.0))
                        if collision_key not in collision_cache:
                            collision_cache[collision_key] = _lines_collide_with_obstacle(
                                lines, font, target_region, lib, icon_variant,
                                inline_faction_style, obstacle_mask)
                        if collision_cache[collision_key]:
                            continue
                    score = _candidate_score(
                        lines, font, target_region, lib, icon_variant, inline_faction_style,
                        keyword_first, index, active_lexicon)
                    choices.append((score, lines, dy))
            if choices:
                choice = min(choices, key=lambda choice: choice[0])
                if best is None or choice[0] < best[0]:
                    best = choice
        if best is None:
            if use_semantics:
                return best_at_size(size, target_region, minimum_lines, include_shift,
                                    pixel_path, probe_shift, False)
            return None
        fitted = (font, best[1])
        return (*fitted, best[2]) if include_shift else fitted

    def balanced(fitted):
        """相邻行极端失衡时局部双向移动内容，达到一半行宽比即停止。"""
        font, lines = fitted
        if text_layout != "smart" or len(lines) < 2:
            return fitted
        adjustable, cursor, separated = [], 0, False
        for line, _, _ in lines:
            if list(items[cursor:cursor + len(line)]) != line:
                return fitted
            adjustable.append(not separated)
            cursor += len(line)
            separated = False
            while cursor < len(items) and (
                    items[cursor][0] == "break"
                    or (items[cursor][0] == "char" and items[cursor][1] == "\n")):
                separated = True
                cursor += 1

        def quality(candidate_lines):
            return _candidate_score(
                candidate_lines, font, region, lib, icon_variant,
                inline_faction_style, keyword_first, 0, lexicon)[1:-2]

        def balance_pair(current, index):
            left, right = current[index - 1][0], current[index][0]
            if not left or not right:
                return current
            icon_w = _icon_widths(left + right, font, lib, icon_variant,
                                  region.get("icon_scale", 1.0), inline_faction_style)

            def pair_ratio(pair):
                widths = [_line_width(line, font, icon_w) for line in pair]
                return min(widths) / max(widths) if max(widths) else 1.0

            initial_ratio = pair_ratio((left, right))
            if initial_ratio >= 0.5:
                return current
            expand_left = _line_width(left, font, icon_w) < _line_width(right, font, icon_w)
            cuts = (range(1, len(right)) if expand_left
                    else range(len(left) - 1, 0, -1))
            base_quality = quality(current)
            best, best_ratio = current, initial_ratio
            best_qualified = best_qualified_key = None
            for cut in cuts:
                if expand_left:
                    new_left, new_right = left + right[:cut], right[cut:]
                else:
                    new_left, new_right = left[:cut], left[cut:] + right
                if _starts_with_closing_punctuation(new_right[0]):
                    continue
                changed = [
                    (new_left, current[index - 1][1], current[index - 1][2]),
                    (new_right, current[index][1], current[index][2]),
                ]
                if any(_line_width(line, font, icon_w) > region["width"]
                       for line, _, _ in changed):
                    continue
                candidate = current[:index - 1] + changed + current[index + 1:]
                candidate_quality = quality(candidate)
                if candidate_quality > base_quality:
                    continue
                if (obstacle_mask is not None and _lines_collide_with_obstacle(
                        changed, font, region, lib, icon_variant,
                        inline_faction_style, obstacle_mask)):
                    continue
                candidate_ratio = pair_ratio((new_left, new_right))
                if candidate_ratio >= 0.5:
                    clause_penalty = not (
                        new_left[-1][0] == "char" and new_left[-1][1] in "，。！？；：")
                    movement = cut if expand_left else len(left) - cut
                    key = (candidate_quality, clause_penalty, movement)
                    if best_qualified_key is None or key < best_qualified_key:
                        best_qualified, best_qualified_key = candidate, key
                elif candidate_ratio > best_ratio:
                    best, best_ratio = candidate, candidate_ratio
            return best_qualified if best_qualified is not None else best

        for index in range(len(lines) - 1, 0, -1):
            if adjustable[index] and not (keyword_first and index == 1):
                lines = balance_pair(lines, index)
        return font, lines

    def narrowed_at_size(size, minimum_lines):
        """默认宽度无居中解时逐像素缩宽救援，采用首个可行宽度。"""
        if best_at_size(size, minimum_lines=1, probe_shift=True) is None:
            return None
        for width in range(int(region["width"]) - 1, 0, -1):
            trial = best_at_size(size, dict(region, width=width), minimum_lines,
                                 pixel_path=False)
            if trial is not None:
                return trial
        return None

    if text_layout == "smart":
        for size in range(max_size, min_size - 1, -1):
            minimum_lines = _minimum_line_count(size)
            fitted = best_at_size(size, minimum_lines=minimum_lines, include_shift=True)
            if fitted is not None:
                result = fitted[:2]
                return result if fitted[2] > 0 else balanced(result)
        # 极小文本框可能没有任何满足最低行数的解；仍给出最大字号的可读结果。
        for size in range(max_size, min_size - 1, -1):
            fitted = best_at_size(size, include_shift=True)
            if fitted is not None:
                result = fitted[:2]
                return result if fitted[2] > 0 else balanced(result)
        if row_runs:
            for use_minimum in (True, False):
                for size in range(max_size, min_size - 1, -1):
                    minimum_lines = _minimum_line_count(size) if use_minimum else 1
                    fitted = narrowed_at_size(size, minimum_lines)
                    if fitted is not None:
                        return balanced(fitted)
        return None

    for size in range(max_size, min_size - 1, -1):
        fitted = best_at_size(size)
        if fitted is not None:
            return fitted
    return None


def _padded_region(region: dict) -> dict:
    """公开排版入口统一保留至少 4px 四边内边距，不修改调用方布局。"""
    padding = min(max(4, region.get("padding", 0)),
                  region["width"] / 2, region["height"] / 2)
    return dict(region, width=max(0, region["width"] - 2 * padding),
                height=max(0, region["height"] - 2 * padding), padding=0)


def _explicit_layout(items, region, lib, font_size=None):
    """off：指定或最大字号、仅显式分行；保留逐行水平居中与文本块竖直居中。"""
    size = region["font_range"][0] if font_size is None else font_size
    if isinstance(size, bool) or not isinstance(size, int) or not 1 <= size <= 8192:
        raise ValueError("text_font_size 必须是 1–8192 的整数")
    font = lib.font(region["font"], size)
    paragraphs, _ = _split_paragraphs(items)
    cx, cy = region["center"]
    ox, oy = region.get("center_offset", [0, 0])
    acx, acy = cx + ox, cy + oy
    lh = _line_height(font, region.get("_line_gap"))
    y0 = acy - len(paragraphs) * lh / 2 + lh / 2
    return font, [(line, acx, y0 + i * lh) for i, line in enumerate(paragraphs)]


def fit_in_region(text: str, region: dict, lib: AssetLibrary,
                  obstacle_mask: Image.Image | None = None,
                  icon_variant: str | None = None, text_layout: str = "smart",
                  text_font_size: int | None = None, semantic_terms=None):
    """按 text_layout 排版，返回 (font, [(行文本, cx, cy)])；适配失败返回 None。

    smart 为默认智能排版；旧 wrap 作为 smart 别名保留；off 仅显式分行且不缩字号，
    可用 text_font_size 覆盖文本区最大字号。[[关键字]] 与 #xx 标记在排版前剥离。
    """
    if text_layout not in TEXT_LAYOUT_MODES:
        raise ValueError(f"未知 text_layout 模式: {text_layout!r}")
    if text_layout == "wrap":
        text_layout = "smart"
    region = _padded_region(region)
    text = _normalize_newlines(text)
    items = parse_items(text)
    if text_layout == "off":
        fitted = _explicit_layout(items, region, lib, text_font_size)
    else:
        row_runs = mask_row_runs(obstacle_mask) if obstacle_mask is not None else None
        fitted = _fit(items, region, lib, row_runs, icon_variant,
                      text_layout=text_layout, obstacle_mask=obstacle_mask,
                      semantic_terms=semantic_terms)
    if fitted is None:
        return None
    font, lines = fitted
    return font, [(_plain(line), cx, cy) for line, cx, cy in lines]


def draw_region(canvas: Image.Image, lib: AssetLibrary, text: str,
                region: dict, obstacle_mask: Image.Image | None = None,
                fill=TEXT_FILL, keyword_fill=None,
                icon_variant: str | None = None,
                inline_faction_style: int = 1, text_layout: str = "smart",
                text_font_size: int | None = None, semantic_terms=None) -> Image.Image:
    """排版并绘制文本。[[关键字]] 段用 keyword_fill 异色绘制（None 时与正文同色）；
    #xx 代码绘制为行内小图标；text_layout 口径同 fit_in_region。"""
    if text_layout not in TEXT_LAYOUT_MODES:
        raise ValueError(f"未知 text_layout 模式: {text_layout!r}")
    if text_layout == "wrap":
        text_layout = "smart"
    region = _padded_region(region)
    text = _normalize_newlines(text)
    items = parse_items(text)
    if text_layout == "off":
        fitted = _explicit_layout(items, region, lib, text_font_size)
    else:
        row_runs = mask_row_runs(obstacle_mask) if obstacle_mask is not None else None
        fitted = _fit(items, region, lib, row_runs, icon_variant, inline_faction_style,
                      text_layout, obstacle_mask=obstacle_mask,
                      semantic_terms=semantic_terms)
    if fitted is None:
        font = lib.font(region["font"], region["font_range"][1])
        lines = _layout_at_size(items, font, region, region["wrap"], row_runs,
                                lib=lib, icon_variant=icon_variant,
                                inline_faction_style=inline_faction_style)
        if lines is None:  # 强排兜底：nowrap 超宽，或最小字号仍排不下（含障碍封死）
            offset = region.get("center_offset", [0, 0])
            lines = [(items, region["center"][0] + offset[0],
                      region["center"][1] + offset[1])]
        if (obstacle_mask is not None and _lines_collide_with_obstacle(
                lines, font, region, lib, icon_variant,
                inline_faction_style, obstacle_mask)):
            lines = []
        fitted = (font, lines)
    font, lines = fitted
    out = canvas.copy()
    icon_scale = region.get("icon_scale", 1.0)
    for line, cx, cy in lines:
        _draw_styled_line(out, line, cx, cy, font, fill, keyword_fill, lib,
                          icon_variant, icon_scale, inline_faction_style)
    return out


def _draw_styled_line(out: Image.Image, line: list[tuple[str, str, bool]],
                      cx: float, cy: float, font: ImageFont.FreeTypeFont,
                      fill, keyword_fill, lib: AssetLibrary,
                      icon_variant: str | None, icon_scale: float = 1.0,
                      inline_faction_style: int = 1) -> None:
    """所有行按可见墨迹的水平紧边界居中，字符段用 anchor=lm 绘制；
    关键字段分段异色，图标项就地缩放粘贴（高=字号×icon_scale，竖直中心对齐行中心）。"""
    if not line:
        return
    has_kw = keyword_fill is not None and any(kw for _, _, kw in line)
    has_icon = any(k == "icon" for k, _, _ in line)
    icon_w = (_icon_widths(line, font, lib, icon_variant, icon_scale, inline_faction_style)
              if has_icon else {})
    left, right = _line_metrics(line, font, icon_w)
    x = cx - (left + right) / 2
    draw = ImageDraw.Draw(out)
    if not has_kw and not has_icon:
        draw.text((x, cy), _plain(line), font=font, anchor="lm", fill=fill)
        return
    run, run_kw = "", line[0][2]
    gap = font.size * _ICON_GAP_EM
    prev = None

    def flush():
        nonlocal x, run
        if run:
            draw.text((x, cy), run, font=font, anchor="lm",
                      fill=keyword_fill if run_kw else fill)
            x += font.getlength(run)
            run = ""

    for kind, v, kw in line:
        if kw != run_kw:
            flush()
            run_kw = kw
        if kind == "icon":
            flush()
            if prev == "char":
                x += gap
            w, h = _icon_size(v, font.size, lib, icon_variant, icon_scale,
                              inline_faction_style)
            icon = _icon_image(v, lib, icon_variant, inline_faction_style).resize(
                (w, h), Image.LANCZOS)
            out.paste(icon, (round(x), round(cy - h / 2)), icon)
            x += w
        else:
            if prev == "icon":
                x += gap
            run += v
        prev = kind
    flush()
