# BWPDIY 轻度视觉精修实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不改变 HTML、JavaScript 和渲染行为的前提下，统一桌面版与在线版的控件、间距、层级和交互状态。

**Architecture:** 两份现有 CSS 分别保存同值设计变量，不新增共享资源。桌面样式追加覆盖，在线基础样式置于响应式规则之前；在线仅递增静态资源缓存版本。

**Tech Stack:** 原生 CSS、Python pytest、Playwright 或 Kimi WebBridge 真实浏览器验证。

## Global Constraints

- 仅修改 `bwpdiy/web/static/editor.css`、`prototype/pyodide/style.css` 和 `prototype/pyodide/sw.js` 的 `RESOURCE_CACHE`。
- 保留 `#26221c`、`#f3efe8`、`#3a3a3a`、`#d9b96a` 的视觉基调，不引入渐变、Web 字体、框架或依赖。
- 不改变 DOM、脚本加载顺序、卡图尺寸、布局坐标、存储、接口和业务行为。
- 在线 `RESOURCE_CACHE` 从 `bwpdiy-online-resources-v23` 递增到 `v24`，`RUNTIME_CACHE` 保持 `v5`。
- 截图与测试数据仅放 `.smoke/`，不提交用户作品或卡图。

---

### Task 1: 同值设计变量与基础控件

**Files:**
- Modify: `bwpdiy/web/static/editor.css`
- Modify: `prototype/pyodide/style.css`
- Modify: `prototype/pyodide/sw.js:3`
- Modify: `docs/superpowers/specs/2026-12-04-ui-visual-polish-design.md`

**Interfaces:**
- Consumes: 现有类名 `.navtab`、`.tab`、`.fv`、`.item`、`.work-item`、`.btnrow`、`.primary-action` 及现有响应式规则。
- Produces: CSS 变量 `--ui-text/muted/border/control/hover/focus/accent/font`；不改变任何 DOM 或 JavaScript 接口。

- [ ] **Step 1: 写入并运行失败的静态检查**

```bash
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -c "from pathlib import Path; files=[Path('bwpdiy/web/static/editor.css'),Path('prototype/pyodide/style.css')]; required=[':root','--ui-accent: #d9b96a','button:focus-visible','.item.active','@media (hover: hover)']; missing=[(str(p),x) for p in files for x in required if x not in p.read_text(encoding='utf-8')]; assert not missing,missing"
```

预期：FAIL，提示两份 CSS 缺少 `:root` 和设计变量。

- [ ] **Step 2: 添加最小视觉规则**

在两份 CSS 顶部设置字体与变量。桌面规则追加到文件末尾；在线相同规则放到首个 `@media (max-width: 1050px)` 之前。

```css
:root {
  --ui-text: #332f28;
  --ui-muted: #6a614f;
  --ui-border: #c9c2b2;
  --ui-control: #fffdf8;
  --ui-hover: #eadfcb;
  --ui-focus: #9d7d35;
  --ui-accent: #d9b96a;
  --ui-font: "Microsoft YaHei UI", "PingFang SC", "Noto Sans CJK SC", sans-serif;
}
body {
  font-family: var(--ui-font);
  font-size: 13px;
  line-height: 1.5;
  color: var(--ui-text);
}
button, input, select, textarea { font: inherit; color: var(--ui-text); }
button {
  box-sizing: border-box;
  min-height: 30px;
  padding: 4px 10px;
  border: 1px solid var(--ui-border);
  border-radius: 4px;
  background: var(--ui-control);
  line-height: 1.3;
  cursor: pointer;
}
button.navtab, button.tab { background: var(--ui-control); }
button.navtab.active, button.tab.active, button.fv.active { background: var(--ui-accent); }
button:disabled { cursor: default; opacity: .55; }
button:focus-visible, input:focus-visible, select:focus-visible,
textarea:focus-visible, summary:focus-visible {
  outline: 2px solid var(--ui-focus);
  outline-offset: 2px;
}
input, select, textarea {
  box-sizing: border-box;
  border: 1px solid var(--ui-border);
  border-radius: 4px;
  padding: 4px 6px;
  background: var(--ui-control);
}
input[type="checkbox"], input[type="file"] {
  padding: 0;
  border: 0;
  background: transparent;
}
input[type="checkbox"] { accent-color: var(--ui-focus); }
textarea { line-height: 1.5; resize: vertical; }
.item, .work-item {
  box-sizing: border-box;
  border: 1px solid transparent;
  border-radius: 4px;
}
.item { min-height: 26px; align-items: center; }
.item.active, .work-item.active { border-color: var(--ui-focus); }
.btnrow { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; }
.btnrow button { margin: 0; }
#c-left h4.cat, #l-sidebar h4 { color: var(--ui-muted); }
#c-mid > div:first-child {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 0 8px;
}
#c-frame-variants, #l-frame-variants {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 4px;
}
#c-frame-variants .fv, #l-frame-variants .fv { margin: 0; }
@media (hover: hover) {
  button:hover:not(:disabled) { background: var(--ui-hover); border-color: #ad9d7c; }
  button.navtab.active:hover, button.tab.active:hover, button.fv.active:hover { background: var(--ui-accent); }
  .item:hover:not(.active), .work-item:hover:not(.active) { background: var(--ui-hover); }
}
```

将 `sw.js` 中资源缓存改为：

```js
const RESOURCE_CACHE = "bwpdiy-online-resources-v24";
const RUNTIME_CACHE = "bwpdiy-online-runtime-v5";
```

- [ ] **Step 3: 重跑静态检查并验证受影响测试**

```bash
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -c "from pathlib import Path; files=[Path('bwpdiy/web/static/editor.css'),Path('prototype/pyodide/style.css')]; required=[':root','--ui-accent: #d9b96a','button:focus-visible','.item.active','@media (hover: hover)']; missing=[(str(p),x) for p in files for x in required if x not in p.read_text(encoding='utf-8')]; assert not missing,missing; s=Path('prototype/pyodide/sw.js').read_text(encoding='utf-8'); assert 'bwpdiy-online-resources-v24' in s and 'bwpdiy-online-runtime-v5' in s"
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_web.py tests/test_pyodide_prototype.py
```

预期：静态检查及测试 PASS。

- [ ] **Step 4: 提交基线实现**

```bash
git add bwpdiy/web/static/editor.css prototype/pyodide/style.css prototype/pyodide/sw.js docs/superpowers/specs/2026-12-04-ui-visual-polish-design.md docs/superpowers/plans/2026-12-04-ui-visual-polish.md
git commit -m "style: 统一编辑器控件与视觉层级"
git push
```

### Task 2: 真实浏览器审查与必要修正

**Files:**
- Modify only when a reproduced visual issue requires it: `bwpdiy/web/static/editor.css`
- Modify only when a reproduced visual issue requires it: `prototype/pyodide/style.css`
- Test output: `.smoke/ui-review/`

**Interfaces:**
- Consumes: Task 1 的 CSS 变量和控件规则。
- Produces: 桌面、平板、手机截图及浏览器交互验收记录；无新增运行时接口。

- [ ] **Step 1: 启动隔离桌面服务与在线服务**

桌面服务显式使用隔离卡库：

```bash
./.venv/Scripts/python.exe -c "from pathlib import Path; import uvicorn; from bwpdiy.web.app import create_app; uvicorn.run(create_app(Path('assets').resolve(),library_dir=Path('.smoke/ui-review/library').resolve(),idle_timeout=0),host='127.0.0.1',port=18631)"
./.venv/Scripts/python.exe prototype/pyodide/server.py --port 18640
```

- [ ] **Step 2: 用真实浏览器执行截图和交互检查**

使用 `webapp-testing` 的 Playwright 流程；不可用时使用 `kimi-webbridge`。每个页面先等待关键控件或 `#c-preview[src]`，不使用固定长等待代替就绪条件。至少执行：

```python
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto("http://127.0.0.1:18631/")
    page.locator("#tutorial-start").click()
    page.locator("#c-preview[src]").wait_for()
    assert page.locator("#c-preview").is_visible()
    page.screenshot(path=".smoke/ui-review/desktop-1440.png", full_page=True)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    assert not errors
    browser.close()
```

桌面继续检查：输入框 `focus-visible`、框品切换、教程退出、使用说明弹窗、高级布局页。在线分别在 `1440×900`、`768×1024`、`390×844` 检查制作页、卡库/编辑底部导航、长按钮文字和横向溢出。卡图样式实际执行一次拖拽；导出控件实际执行一次 PNG 下载或长按导出弹窗。

- [ ] **Step 3: 按截图做最小修正并复查**

只有出现可复现的遮挡、文字裁切、异常滚动、焦点不可见或移动端覆盖时才调整对应选择器。每处修正后重拍同一视口，并复跑：

```bash
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_web.py tests/test_pyodide_prototype.py
git diff --check
```

- [ ] **Step 4: 审查设计约束并完成提交**

使用 `web-design-guidelines` 针对性检查焦点、触控、长文本和响应式；不采纳与项目定案冲突的通用 redesign 建议。确认没有 HTML/JS 行为差异，缓存只递增一级，截图未进入 Git。

```bash
git add bwpdiy/web/static/editor.css prototype/pyodide/style.css
git commit -m "style: 修正响应式控件视觉细节"
git push
```

若没有需要修正的问题，不创建空提交，直接复用 Task 1 提交并汇报验证结果。
