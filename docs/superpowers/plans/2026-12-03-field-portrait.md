# 幻境斜方框小图 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为主要式神以外的幻境牌增加独立卡图参数的斜方框小图、白色耐久角标、WebGUI 预览/导出和 BWPro 渲染入口，并构建 2.1.0 预览 exe。

**Architecture:** 复用 `duo_frame` 单槽位合成与 `portrait` 数据段，以共享私有实现保持式神头像逐像素不变；新增 `render_field_portrait` 负责耐久校验和角标合成。Web 沿用现有预览接口，前端以统一资格判断复用输入、鼠标与导出逻辑。

**Tech Stack:** Python 3.12+、Pillow、FastAPI、PyYAML、原生 JavaScript、pytest、Node.js、PyInstaller。

## Global Constraints

- 设计来源：`docs/superpowers/specs/2026-12-03-field-portrait-design.md`。
- 版本为 2.1.0，只构建预览 exe，不创建 GitHub Release。
- 幻境小图耐久固定白色，不提供颜色参数，不读取大卡 `durability_color`。
- `portrait` 仅主要式神和幻境可用；衍生物式神及其他类型不开放。
- 不修改默认布局，不在线版增加对应界面，不改变现有 `render_portrait` 签名和输出。
- Windows Git Bash 测试命令：`PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q`。
- 每次 commit 后执行 `git push`；提交信息使用中文 conventional 格式。

---

### Task 1: 幻境小图渲染核心

**Files:**
- Modify: `bwpdiy/render/duo.py:133-201`
- Test: `tests/test_badges.py:778-824`
- Test: `tests/test_render_size.py`

**Interfaces:**
- Consumes: `AssetLibrary`、`fit_artwork`、`render_element`、`scale_layout`、`resolve_target_size`、协战 `duo_frame` 与幻境 `durability` 布局。
- Produces: `render_field_portrait(lib, elem, art_ref, durability, durability_elem, scale=2, with_frame=True, width=None, height=None) -> Image.Image`；既有 `render_portrait` 保持不变。

- [ ] **Step 1: 写渲染失败测试**

在 `tests/test_badges.py` 使用现有 `assets_dir/sample_art` fixtures 与 `_duo_elem()`，增加：

```python
def test_render_field_portrait_durability(assets_dir, sample_art):
    from bwpdiy.render.duo import render_field_portrait
    lib = AssetLibrary(assets_dir)
    art = {"path": str(sample_art), "offset_x": 0, "offset_y": 0,
           "scale": 1.0, "rotate": 0}
    stat = {"kind": "stat", "field": "durability", "pos": [251, 482],
            "icon_size": 70, "num_offset": [1, 3], "font_size": 52}
    five = render_field_portrait(lib, _duo_elem(), art, 5, stat)
    six = render_field_portrait(lib, _duo_elem(), art, 6, stat)
    zero = render_field_portrait(lib, _duo_elem(), art, 0, stat)
    assert opaque(five) > 0
    assert list(five.getdata()) != list(six.getdata())
    assert list(five.getdata()) != list(zero.getdata())
    moved = render_field_portrait(
        lib, _duo_elem(), {**art, "offset_x": 8}, 5, stat)
    assert list(five.getdata()) != list(moved.getdata())
```

再参数化 `(-1, True, 1.5, 10000000000)`，断言 `ValueError`；运行现有 `test_render_portrait_layers_and_scale`、`test_render_portrait_faction_badge` 和 `test_render_portrait_without_frame`，确保式神路径不变。

- [ ] **Step 2: 运行测试确认失败**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_badges.py -k field_portrait`
Expected: FAIL，原因是 `render_field_portrait` 尚不存在。

- [ ] **Step 3: 实现共享单槽位与耐久合成**

把 `render_portrait` 的底图、卡图、斜框和派系绘制收进私有辅助函数，公开入口仅增加参数校验和可选耐久组件。耐久角标通过现有 stat 渲染器生成独立紧致组件，中心定位为：

```python
stat_anchor = (center[0] + round(back_size * 0.25),
               center[1] + round(back_size * 0.25))
field_card = {"type": "幻境", "durability": durability}  # 固定白色
```

`durability_elem` 在 `scale=2` 时使用原尺寸，其他比例用 `scale_layout(durability_elem, render_scale / 2)`。生成组件时保留锚点相对紧致 bbox 的偏移，并把它计入默认方形边界，避免多位数被裁切。目标尺寸流程为：

```python
default = _render_field_at_scale(scale)
target = resolve_target_size(default.size, width, height)
if target is not None:
    return _render_field_at_scale(scale * target[0] / default.width, target[0])
return default
```

私有 `_render_field_at_scale(render_scale, exact_side=None)` 捕获当前调用的布局、卡图和耐久参数，负责一次完整原生绘制；第二次调用必须按更大/更小比例重载资源、重算卡图和数字，不允许对 `default` 调用 `resize`。

- [ ] **Step 4: 增加原生尺寸与裸框测试**

在 `tests/test_render_size.py` 断言 `width=320` 输出 `(320, 320)`、`height=160` 输出 `(160, 160)`、非法比例抛 `ValueError`；`with_frame=False` 仍有耐久且数字为白色。用 10 位耐久断言 alpha bbox 不触碰输出边缘，验证边界计算。

- [ ] **Step 5: 运行渲染测试**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_badges.py tests/test_render_size.py tests/test_pipeline.py`
Expected: PASS，且既有头像与卡图测试无回归。

- [ ] **Step 6: 提交并推送**

```bash
git add bwpdiy/render/duo.py tests/test_badges.py tests/test_render_size.py
git commit -m "feat: 增加幻境斜方框小图渲染"
git push
```

### Task 2: 数据校验、多版本同步与 Web 接口

**Files:**
- Modify: `bwpdiy/store/schema.py:14-46,176-195`
- Modify: `bwpdiy/store/projects.py:642-652`
- Modify: `bwpdiy/web/app.py:29,462-498`
- Test: `tests/test_store.py`
- Test: `tests/test_web_projects.py:843-905`

**Interfaces:**
- Consumes: Task 1 的 `render_field_portrait`。
- Produces: 幻境 `portrait` 持久化与版本同步；现有 `portrait_preview` 接受主要式神和幻境。

- [ ] **Step 1: 写 schema、同步和接口失败测试**

增加以下核心断言，完整卡数据沿用各文件现有 fixtures：

```python
assert validate_card({"type": "幻境", "name": "幻境", "durability": 5,
                      "portrait": {"offset_x": 4, "scale": 1.2}}) == []
assert any("portrait" in e for e in validate_card(
    {"type": "战斗", "name": "战斗", "portrait": {"scale": 1.2}}))
```

Web 测试保存一张 `type="幻境", durability=5` 的卡，POST 空表单和以下覆盖均应返回 PNG：

```python
{"card": {"type": "幻境", "name": "幻境", "durability": 6,
          "durability_color": "red",
          "portrait": {"offset_x": 7, "scale": 1.1}}}
```

响应必须与耐久 5 的图不同；再直接比较相同耐久下有无 `durability_color` 的响应字节，二者必须完全一致。其他类型和衍生物式神仍返回 400。

- [ ] **Step 2: 运行测试确认失败**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_store.py tests/test_web_projects.py -k "portrait or field"`
Expected: 幻境 `portrait` 白名单和接口类型判断相关用例 FAIL。

- [ ] **Step 3: 实现最小数据与接口改动**

schema 白名单增加：

```python
if ctype == "幻境":
    allowed.add("portrait")
```

将版本共享字段从 `("layout", "artwork")` 扩为 `("layout", "artwork", "portrait")`，同步函数 docstring 一并更新。Web 分支保持以下结构：

```python
if card_data.get("type") == "式神" and card_data.get("shikigami"):
    raise HTTPException(400, "衍生物式神不使用头像预览")
if card_data.get("type") not in ("式神", "幻境"):
    raise HTTPException(400, "小图预览仅适用于式神或幻境牌")
# 幻境调用 render_field_portrait(..., card_data["durability"], durability_elem)
# 不做 int() 强制转换，由渲染入口拒绝 bool/浮点数；不传 durability_color。
# 式神仍调用原 render_portrait。
```

从同一 `layouts` 字典取 `协战.elements.duo_frame` 和 `幻境.elements.durability`，任一缺失仍返回 422。

- [ ] **Step 4: 运行数据与接口测试**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_store.py tests/test_web_projects.py tests/test_web.py`
Expected: PASS。

- [ ] **Step 5: 提交并推送**

```bash
git add bwpdiy/store/schema.py bwpdiy/store/projects.py bwpdiy/web/app.py tests/test_store.py tests/test_web_projects.py
git commit -m "feat: 接入幻境小图存储与预览接口"
git push
```

### Task 3: 编辑器交互、文档与版本

**Files:**
- Modify: `bwpdiy/web/static/editor-cards.js:824-989,1334-1360,1399-1405,1642-1694,1835-1853`
- Modify: `bwpdiy/web/static/editor.html:78,156`
- Modify: `bwpdiy/store/schema.py:1-46`（仅同步注释中仍存在的旧描述）
- Test: `tests/test_web.py` 现有 Node 拼接测试
- Modify: `docs/integration.md`、`docs/terminology.md`、`AGENTS.md`
- Modify: `bwpdiy/changelog.py`、`README.md`、`bwpdiy/__init__.py`、`pyproject.toml`、`uv.lock`

**Interfaces:**
- Consumes: Task 2 的双类型 `portrait_preview`。
- Produces: 幻境独立小图参数、预览、鼠标编辑与导出；2.1.0 文档和包版本。

- [ ] **Step 1: 写前端资格与交互失败测试**

从真实 `editor-cards.js` 抽取新 helper，在 Node 测试断言：

```javascript
portraitEligible({type: '式神'}) === true;
portraitEligible({type: '式神', shikigami: '召唤者'}) === false;
portraitEligible({type: '幻境'}) === true;
portraitEligible({type: '战斗'}) === false;
```

扩展前端静态断言：幻境使用 `portrait` 输入 ID，导出文本为「导出小图」，导出文件后缀为 `_小图.png`，鼠标通道不再仅允许 `isMainShikigami`。

- [ ] **Step 2: 运行前端测试确认失败**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_web.py -k "portrait or derived_shikigami"`
Expected: 新资格和导出文案断言 FAIL。

- [ ] **Step 3: 实现统一资格与动态文案**

新增并使用：

```javascript
function portraitEligible(card) {
  return !!card && (isMainShikigami(card) || card.type === '幻境');
}
```

替换预览显隐、独立参数、鼠标通道、斜方框开关和导出按钮的资格判断。式神保留「头像框/导出头像/_头像.png」；幻境显示「小图框/导出小图/_小图.png」。`exportPortrait` 入口改为允许 `portraitEligible(formData)`，内部仍 POST 同一路由。不要复制第二套预览定时器或响应序号。

- [ ] **Step 4: 更新使用说明与集成契约**

`docs/integration.md` 增加 `render_field_portrait` 完整签名和示例：

```python
field = render_field_portrait(
    lib, layouts["协战"]["elements"]["duo_frame"], art,
    5, layouts["幻境"]["elements"]["durability"])
```

明确固定白字、独立 `art_ref`、0 与 10 位上限、原生尺寸规则。`AGENTS.md` 将 `portrait` 与版本共享规则改成主要式神+幻境；`changelog.py` 新增 2.1.0，不写默认布局变更警告。`bwpdiy/__init__.py`、`pyproject.toml`、`uv.lock` 和 README 当前版本统一为 **2.1.0**。

- [ ] **Step 5: 运行前端及受影响全链路测试**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_web.py tests/test_store.py tests/test_web_projects.py tests/test_badges.py tests/test_render_size.py`
Run: `node --check bwpdiy/web/static/editor-cards.js`
Expected: 全部 PASS，Node 无语法错误。

- [ ] **Step 6: 提交并推送**

```bash
git add bwpdiy/web/static/editor-cards.js bwpdiy/web/static/editor.html bwpdiy/store/schema.py tests/test_web.py docs/integration.md docs/terminology.md AGENTS.md bwpdiy/changelog.py README.md bwpdiy/__init__.py pyproject.toml uv.lock
git commit -m "feat: 完成幻境小图编辑与导出"
git push
```

### Task 4: 全量验证与预览 exe

**Files:**
- Create: `releases/BWPDIY-v2.1.0.exe`
- Remove after local verification: `releases/BWPDIY-v2.1.0.exe.sha256`（仅预览、未上传 Release，不纳入版本控制）

**Interfaces:**
- Consumes: Tasks 1-3 的完整实现。
- Produces: 可实际启动并渲染幻境小图的 2.1.0 Windows 预览 exe。

- [ ] **Step 1: 检查差异与废弃描述**

Run: `git diff --check`
搜索 `式神专属.*portrait`、`头像预览仅适用于式神` 和 `durability_color`，确保新代码与文档不残留幻境小图可变颜色的旧描述；大卡自身颜色功能不得删除。

- [ ] **Step 2: 跑全量测试**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q`
Expected: 0 failures；既有弃用警告不视为失败。

- [ ] **Step 3: 构建 exe 并校验哈希**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe scripts/build_exe.py`
用 Python 读取 `.sha256` 首列并对 exe 计算 SHA256，二者必须一致。

- [ ] **Step 4: 实际启动 exe 冒烟**

在 `build/` 下建立临时 HOME/USERPROFILE 和 cwd，以 `--port 18630 --no-browser --no-idle-stop` 启动；轮询 `/api/version` 断言 2.1.0，GET `/` 断言包含小图文案。创建一个只含临时幻境卡和卡图的隔离 library，POST 未保存表单到 `portrait_preview`，断言 200、`image/png` 和 PNG 非空；最后 POST `/api/shutdown` 并确认进程退出。

- [ ] **Step 5: 收尾**

确认 `git status --short --branch` 干净、exe 位于 `releases/BWPDIY-v2.1.0.exe`，不执行 `gh release create`。向用户给出预览文件路径、全量测试数和已验证的幻境小图调用结果。
