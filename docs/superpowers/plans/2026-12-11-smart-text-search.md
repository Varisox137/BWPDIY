# 智能排版分段搜索实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让卡牌智能排版在每个字号下搜索真正可行的最少行数方案，并在同字号、同行数时优先平衡实际上下 padding，再缩窄临时文本区。

**Architecture:** 保留 `fit_in_region` 与 `_fit` 的公开行为和外层字号/缩宽流程，只把 `_layout_at_size` 的逐段贪心换行替换为动态规划。强制换行仍拆分段落，语义标签改为段落内的优选断点；候选评分增加按真实墨迹计算的上下 padding 差。

**Tech Stack:** Python 3.12、Pillow、pytest；不新增依赖。

## Global Constraints

- 设计依据：`docs/superpowers/specs/2026-12-11-smart-text-search-design.md`。
- 仅改变卡牌 `text_layout="smart"`；`off`、机制框、原始输入、持久化布局和公开渲染 API 不变。
- 保留 20/16/12px 及以下至少 4/5/6 行、最小 4px 内边距、35% 单行语义前缀阈值和全部断行安全规则。
- 行宽按墨迹紧边界计算，保留段内 advance、字距、高亮与内嵌图标行为。
- 测试命令使用 Windows Git Bash 与 `./.venv/Scripts/python.exe`；每次 commit 后执行 `git push`。

---

### Task 1: 分段动态规划与语义断点

**Files:**
- Modify: `bwpdiy/render/text.py:301-617`
- Test: `tests/test_text.py`

**Interfaces:**
- Consumes: 现有 `parse_items`、`_split_paragraphs`、`_separate_leading_keywords`、`_conditional_breakpoints`、`_line_width`、`_break_penalties` 和 `span_at(y)`。
- Produces: `_wrap_paragraph_dp(paragraph, start_y, span_at, lh, y_bottom, font, icon_w, semantic_points=frozenset(), aesthetic=False) -> list[list[item]] | None`；`_layout_at_size` 的现有签名和返回结构不变。

- [ ] **Step 1: 写行宽随 y 变化时的非贪心失败用例**

在 `tests/test_text.py` 添加以下测试。固定行容量依次为 10、4、12；贪心第一行放下 6+4 后会被第二行封死，最佳路径必须给第一行只放 6。

```python
def test_smart_dp_replans_when_row_widths_change(assets_dir, monkeypatch):
    from bwpdiy.render.text import _wrap_paragraph_dp, parse_items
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
    lines = _wrap_paragraph_dp(
        items, start_y, span_at, lh, 35, font, {},
    )
    assert lines is not None
    assert [[value for _, value, _ in line] for line in lines] == [
        ["甲"], ["乙"], ["丙", "丁"],
    ]
```

- [ ] **Step 2: 写真实形态牌回归用例**

用包内 `default_layout.json` 和真实 stat 元素生成障碍，避免读取用户布局或 BWPro 数据。捕获 `_draw_static` 传给文本层的实际 region/mask 后单独调用 `fit_in_region`，防止递归捕获。

```python
def test_smart_dp_finds_larger_font_with_original_manual_paragraphs(
        assets_dir, monkeypatch):
    import json
    from pathlib import Path
    from PIL import Image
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
```

- [ ] **Step 3: 运行新用例确认失败**

Run:

```bash
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_text.py -k "dp_replans or dp_finds_larger"
```

Expected: 第一个用例因 `_wrap_paragraph_dp` 不存在而失败；第二个在加入第一个实现前仍失败，当前结果为 14px／5 行。

- [ ] **Step 4: 实现固定起点的分段动态规划**

新增 `_wrap_paragraph_dp`。用 `(next_item, line_count)` 保存状态，因此当前行中心恒为 `start_y + line_count * lh`；每个状态只保留该状态下的最佳前缀，最终按 `(行数, -语义断行数, 断行罚项, 行宽不均衡度, 稳定序号)` 选完整路径。

核心转移按以下结构实现，不使用指数级换行组合：

```python
states = {(0, 0): ([], 0)}  # (item, 已用行数) -> (行列表, 语义断行数)
for line_count in range(len(paragraph)):
    for start in range(len(paragraph)):
        prefix = states.get((start, line_count))
        if prefix is None:
            continue
        y = start_y + line_count * lh
        if y + lh / 2 > y_bottom:
            continue
        span = span_at(y)
        if span is None:
            continue
        for end in range(start + 1, len(paragraph) + 1):
            line = paragraph[start:end]
            if _line_width(line, font, icon_w) > span[1] - span[0]:
                break
            if end < len(paragraph) and _starts_with_closing_punctuation(paragraph[end]):
                continue
            semantic = end in semantic_points and _semantic_break_allowed(
                paragraph, line, line_count, span, font, icon_w)
            # 写入 (end, line_count + 1)，同状态按语义/罚项/不均衡度比较。
```

实现时使用现有 `_NO_LINE_START` 判断，新增小助手 `_starts_with_closing_punctuation` 和 `_semantic_break_allowed`，不要复制标点集合。`semantic_points` 由 `_conditional_breakpoints(paragraph)` 得到；单行前缀低于可用宽度 35% 时允许自然断行但不给予语义奖励，多行前缀直接给予奖励。只有 `aesthetic=True` 时才让软罚项参与路径比较，闭标点行首仍在所有自动路径中禁止。

- [ ] **Step 5: 接入 `_layout_at_size` 并收敛候选生成**

把 `wrap_from` 内逐 item 的贪心循环替换为逐段调用 `_wrap_paragraph_dp`，每段结束后推进 `y += len(segment_lines) * lh`。保留首次自上而下排版、竖直居中重排和行数稳定循环。

在 smart 模式只对原 items 调用一次 `_separate_leading_keywords`，删除 `_smart_candidates` 的位掩码组合；`_fit` 改为单个候选。`_candidate_score` 的语义断行数从最终行列表实际位于行首的 `_CONDITION_LABELS` 计算，强制显式换行产生的标签在各候选间相同，不影响排序。保留 `keyword_first` 对首行关键字行宽均衡的排除。

- [ ] **Step 6: 运行文本测试并修正差异**

Run:

```bash
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_text.py
```

Expected: 新回归为 16px／6 行，其余文本测试全部通过。若旧断言与新“最大字号→最少行数→语义断行”口径冲突，先核对实际候选，不通过放宽标点或障碍校验来消错。

- [ ] **Step 7: 提交并推送**

```bash
git add bwpdiy/render/text.py tests/test_text.py
git commit -m "feat(排版): 搜索分段最少行数方案"
git push
```

### Task 2: 实际上下 padding 优先于缩宽与行宽均衡

**Files:**
- Modify: `bwpdiy/render/text.py:503-617`
- Test: `tests/test_text.py`

**Interfaces:**
- Consumes: Task 1 的 `_candidate_score`、`_fit.balanced`、`_icon_size` 和字体 `getbbox(..., anchor="lm")`。
- Produces: `_vertical_padding_delta(lines, font, region, lib, icon_variant, inline_faction_style) -> float`，输入输出均不修改。

- [ ] **Step 1: 写垂直留白优先级失败用例**

两组结果同为两行、同字号、无语义或标点罚项；A 行宽更不均衡但上下 padding 更接近，新规则应先选 A，旧规则会因 imbalance 选 B。

```python
def test_smart_vertical_padding_precedes_line_imbalance(assets_dir):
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
```

- [ ] **Step 2: 运行用例确认旧评分失败**

Run:

```bash
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_text.py -k "vertical_padding_precedes"
```

Expected: FAIL，旧元组在 padding 之前比较 imbalance，右侧候选胜出。

- [ ] **Step 3: 实现真实墨迹垂直边界和评分**

新增 `_line_vertical_bounds`，按 `_draw_styled_line` 的同一口径累计文字 run 与图标：文字使用 `font.getbbox(run, anchor="lm")` 的 `cy + top/bottom`，图标使用 `cy ± icon_height / 2`。空行返回 `None`。

```python
def _vertical_padding_delta(lines, font, region, lib,
                            icon_variant, inline_faction_style):
    first = _line_vertical_bounds(lines[0][0], lines[0][2], font, lib,
                                  region.get("icon_scale", 1.0),
                                  icon_variant, inline_faction_style)
    last = _line_vertical_bounds(lines[-1][0], lines[-1][2], font, lib,
                                 region.get("icon_scale", 1.0),
                                 icon_variant, inline_faction_style)
    if first is None or last is None:
        return 0.0
    cy, half_h = region["center"][1], region["height"] / 2
    top_padding = first[0] - (cy - half_h)
    bottom_padding = (cy + half_h) - last[1]
    return abs(top_padding - bottom_padding)
```

在 `_candidate_score` 中把返回值插入 `*penalties` 之后、`imbalance` 之前。`best_at_size` 因而先选上下 padding 最均衡的 dy；`balanced` 每次试算宽度仍调用它，随后才以更小宽度和行宽均衡处理平局。若缩宽发现更少行数，继续以新行数重新搜索，不让 padding 反转行数优先级。

- [ ] **Step 4: 运行全部文本测试**

Run:

```bash
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_text.py
```

Expected: 全部通过，尤其保留角标触界平移、竖直候选最少行数、动态缩宽和显式换行测试。

- [ ] **Step 5: 提交并推送**

```bash
git add bwpdiy/render/text.py tests/test_text.py
git commit -m "feat(排版): 优先平衡文本上下留白"
git push
```

### Task 3: 文档、在线缓存与端到端验收

**Files:**
- Modify: `bwpdiy/render/text.py:1-24`
- Modify: `docs/terminology.md:23-28`
- Modify: `AGENTS.md:59-62`
- Modify: `prototype/pyodide/sw.js`

**Interfaces:**
- Consumes: Tasks 1–2 的最终搜索与评分行为。
- Produces: 与实现一致的文档；在线运行时缓存从当前 `bwpdiy-online-runtime-v8` 递增到 `v9`，静态资源缓存保持 `v27`。

- [ ] **Step 1: 同步模块说明与文档**

把旧的“贪心换行、位掩码候选、行宽均衡先于 padding”描述统一改成：

```text
smart 按强制换行分段动态规划，全局优先最大字号，同字号先最少行数，
再比较语义断行、断行罚项和实际上下 padding 差；随后保持字号与行数
动态缩窄临时文本区，最后比较行宽均衡。原始输入与保存布局不变。
```

术语表保留现有关键字全集、最低行数门槛、35% 阈值和 `off` 说明，不重复粘贴代码。`RUNTIME_CACHE` 仅递增一级，确认 `RESOURCE_CACHE` 不变。

- [ ] **Step 2: 运行受影响测试与静态检查**

Run:

```bash
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_text.py tests/test_pipeline.py
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_pyodide_prototype.py
```

Expected: 全部通过，管线分层行为和在线运行时缓存断言均保持有效。

- [ ] **Step 3: 用真实卡牌接口验收**

在隔离 HOME 下用包内默认布局渲染「川沼怪谈」同内容卡牌，捕获 `draw_region` 的最终 `fit_in_region` 结果，确认原文为 16px／6 行且没有额外手动换行；再比较加入「和贯通」前换行的版本，确认不会因此错误降低字号。记录一次默认渲染耗时，检查动态规划没有引入明显卡顿。

同时运行一次全量测试作为本轮核心渲染改动收尾：

```bash
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q
```

Expected: 全部通过；不修改或提交 `library/` 用户数据。

- [ ] **Step 4: 审查 diff、提交并推送**

```bash
git diff --check
git status --short
git add AGENTS.md bwpdiy/render/text.py docs/terminology.md prototype/pyodide/sw.js
git commit -m "docs(排版): 同步分段搜索与留白规则"
git push
```

Expected: 工作区无本轮遗漏改动；版本号与 Release 不在本次未经要求的发布范围内。
