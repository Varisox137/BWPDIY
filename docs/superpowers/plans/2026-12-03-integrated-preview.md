# 制作页整合预览与幻境小图布局 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 移除独立对局预览页，把大卡、对局式神小卡和临时状态控制合并到制作页；同时提供独立的「幻境小图」全局布局并去掉其橙色高光外框。

**Architecture:** 保留现有大卡、entity 和 portrait 渲染 API。`editor-battle.js` 改为制作页临时状态控制器，大卡请求合并临时覆盖，小卡使用独立预览通道；`editor-layout.js` 增加幻境小图专用模式，读写包内和用户布局中的独立段。

**Tech Stack:** Python 3.12+、Pillow、FastAPI、原生 JavaScript、pytest、Node.js、PyInstaller。

## Global Constraints

- 当前版本保持 2.1.0，本轮只更新预览 exe，不创建 GitHub Release。
- 临时状态不写盘、不置脏；切换卡牌重置，提供「重置临时状态」。
- 制作页始终显示大卡；适用的对局小卡与头像/幻境小图在大卡下方并排。
- 幻境小图跳过 `duo/highlight_1.png` 橙色高光，保留 `frame_1.png`；式神与协战不变。
- 新布局段内部键为 `幻境小图`，UI 顺序为六卡型 → 式神小卡 → 幻境小图 → 机制。
- 包内默认布局变化必须在 2.1.0 更新说明首条加粗提示。
- 每次 commit 后 `git push`；测试使用 `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q`。

---

### Task 1: 独立幻境小图布局与无橙框渲染

**Files:**
- Modify: `bwpdiy/render/default_layout.json`
- Modify: `bwpdiy/render/layout.py`
- Modify: `bwpdiy/render/size.py`
- Modify: `bwpdiy/render/duo.py`
- Modify: `bwpdiy/web/app.py`
- Test: `tests/test_badges.py`, `tests/test_layout.py`, `tests/test_web.py`, `tests/test_web_projects.py`

**Interfaces:**
- Consumes: 现有 `render_field_portrait` 和项目小图接口。
- Produces: `layouts['幻境小图'].elements={duo_frame,durability}`；`POST /api/field-portrait-preview`；`render_field_portrait(..., info=None)` 回填画布原点。

- [ ] **Step 1: 写默认段、橙框和布局 API 失败测试**

断言新段存在且与协战/幻境大卡解耦；修改 `duo_frame.frame_size` 或 `durability.pos` 后输出必须变化。用真实 `highlight_1` 与 `frame_1` 像素区域验证幻境不再包含橙色高光，而 `render_portrait` 原输出逐像素不变。布局预览 POST：

```python
response = client.post('/api/field-portrait-preview', json={
    'durability': 5,
    'layout': {'elements': {
        'duo_frame': {'kind': 'duo_frame', 'pos': [91, 91],
                      'back_size': 112, 'frame_size': 134,
                      'frame_offset': [0, -2]},
        'durability': {'kind': 'stat', 'field': 'durability',
                       'pos': [119, 119], 'icon_size': 70,
                       'num_offset': [1, 3], 'font_size': 52},
    }})
assert response.status_code == 200
assert response.headers['content-type'] == 'image/png'
```

- [ ] **Step 2: 运行测试确认失败**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_layout.py tests/test_badges.py tests/test_web.py -k "field_portrait or field_layout"`
Expected: 新段和预览路由不存在导致 FAIL。

- [ ] **Step 3: 实现默认布局与加载补齐**

`幻境小图` 默认采用 2 倍实际坐标：`duo_frame.pos=[91,91]`、`back_size=112`、`frame_size=134`、`frame_offset=[0,-2]`；耐久 `pos=[119,119]`，其余样式复制当前幻境大卡耐久。`load_layouts` 对缺失段和缺失元素深拷贝补齐，不改写现有六卡型或对局式神。

- [ ] **Step 4: 实现真实坐标渲染与无橙框**

幻境底图/卡图/框线使用上述 2 倍布局直接绘制，`scale=2` 为基准，其他目标尺寸按 `render_scale/2` 原生缩放。`duo_frame.pos` 控制底图中心，`durability.pos` 控制耐久中心；两者共同决定防裁切边界。只绘制 `frame_1`，不绘制 `highlight_1` 和派系标。`with_frame=False` 仍保留卡图和耐久。

增加可选 `info`：

```python
def render_field_portrait(..., width=None, height=None, info=None):
    # info['crop_origin'] = [origin_x, origin_y]
```

- [ ] **Step 5: 接入项目与布局预览接口**

项目 `portrait_preview` 改读 `幻境小图` 段。新增 `/api/field-portrait-preview`，无项目时使用 `web/sample_art.png`，接受非负耐久和显式布局，返回 PNG 与 `X-Crop-Offset`。`PUT /api/layout` 对该段要求对象且含 `elements.duo_frame/elements.durability` 对象，并沿用有限数值校验。

- [ ] **Step 6: 验证并提交**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_badges.py tests/test_render_size.py tests/test_layout.py tests/test_web.py tests/test_web_projects.py`

```bash
git add bwpdiy/render bwpdiy/web/app.py tests/test_badges.py tests/test_render_size.py tests/test_layout.py tests/test_web.py tests/test_web_projects.py
git commit -m "feat: 独立幻境小图布局并移除橙框"
git push
```

### Task 2: 布局页加入幻境小图

**Files:**
- Modify: `bwpdiy/web/static/editor-layout.js`
- Modify: `bwpdiy/web/static/editor.html`
- Test: `tests/test_web.py`

**Interfaces:**
- Consumes: Task 1 的 `/api/field-portrait-preview` 和 `幻境小图` 布局。
- Produces: `fieldLayoutMode`、`selectFieldLayout()`；内部 `对局式神` 按钮显示为「式神小卡」。

- [ ] **Step 1: 写 Node 顺序与模式失败测试**

执行真实 `buildTypes`，断言：

```javascript
assert.deepStrictEqual(tabs, [...TYPES, '式神小卡', '幻境小图', '机制']);
selectFieldLayout();
assert.strictEqual(typeLayout(), layouts['幻境小图']);
```

选择 `duo_frame` 时只显示底图中心、底图大小、框大小和框线偏移；选择耐久时显示位置、图标尺寸、数字偏移和字号，不显示派系、第二槽位或高光参数。

- [ ] **Step 2: 运行确认失败**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_web.py -k "layout_types or field_layout"`
Expected: 缺少幻境小图按钮和模式导致 FAIL。

- [ ] **Step 3: 实现专用模式**

`typeLayout()`、`layoutRegions()`、还原目标、脏检查、切换 active 和刷新分派纳入 `fieldLayoutMode`。样卡区只提供非负「耐久」输入。预览 POST 新接口，画布按 2 倍 CSS 尺寸显示；式神小卡布局预览由当前 3 倍同步降为 2 倍。通用绿色位置点和拖拽直接修改 `duo_frame.pos`、`durability.pos`。框品按钮在该模式禁用。

- [ ] **Step 4: 验证并提交**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_web.py tests/test_layout.py`
Run: `node --check bwpdiy/web/static/editor-layout.js`

```bash
git add bwpdiy/web/static/editor-layout.js bwpdiy/web/static/editor.html tests/test_web.py
git commit -m "feat: 布局页增加幻境小图"
git push
```

### Task 3: 将对局临时预览合并到制作页

**Files:**
- Modify: `bwpdiy/web/static/editor.html`
- Modify: `bwpdiy/web/static/editor.css`
- Modify: `bwpdiy/web/static/editor-core.js`
- Modify: `bwpdiy/web/static/editor-main.js`
- Modify: `bwpdiy/web/static/editor-cards.js`
- Modify: `bwpdiy/web/static/editor-battle.js`
- Test: `tests/test_web.py`

**Interfaces:**
- Consumes: `/api/entity-preview`、项目卡预览和现有临时状态控件。
- Produces: `battleRenderCard()`、`resetBattleState()`；制作页小卡预览和导出，不再有 `tab-battle`。

- [ ] **Step 1: 写合并后行为失败测试**

Node 驱动真实控制器并断言：

```javascript
// 大卡基础内容来自当前 formData，仅临时键来自 battleCardState
formData = {type: '战斗', name: '新名字', level: 2};
battleCardState = {...formData, name: '旧名字', burst: -2};
assert.deepStrictEqual(battleRenderCard(), {...formData, burst: -2});
// 临时修改不设置 cDirty；resetBattleState() 恢复当前卡牌默认状态
```

DOM 行为断言：顶栏无 battle tab；式神同时显示大卡和 entity 小卡，形态/觉醒同时显示两者，其他类型隐藏小卡；小卡与 portrait 的显示共同控制 `c-subpreviews`。切换 project/stem 重置临时状态，慢响应不得覆盖新卡。

- [ ] **Step 2: 运行确认失败**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_web.py -k "battle or subpreview"`
Expected: 合并接口和新 DOM 行为断言 FAIL。

- [ ] **Step 3: 改 DOM 与导航**

删除顶栏 battle 按钮和 `tab-battle`，移除 `#battle` 深链及 showTab 进出逻辑。把 entity 图片、导出按钮和状态错误放入 `c-subpreviews`；右栏 `c-form` 后增加：

```html
<details id="b-panel">
  <summary>对局临时状态</summary>
  <button id="b-btn-reset" type="button">重置临时状态</button>
  <div id="b-form"></div>
</details>
```

`c-subpreviews` 中 entity 在前、portrait 在后。`b-panel` 由扩展功能控制，tutorial/机制/未选卡时隐藏。

- [ ] **Step 4: 合并大卡临时覆盖**

`battleRenderCard()` 以当前 `formData` 为基础，只合并等级、勾玉色、爆能、特殊状态和各 stat 颜色；缺省等级保持原卡，不自动添加 1 级。项目预览、表单预览和大卡导出统一走该函数，但保存仍只提交 `formData`。教程不使用临时覆盖。

- [ ] **Step 5: 合并小卡与双组控件**

按 `curProject/curCard` 识别条目切换并重置；重置按钮重建大卡覆盖和 entity 默认状态。右栏分别显示「大卡临时状态」和「对局小卡临时状态」，不再按样式二选一。entity 请求使用当前 `formData + battleEntityState`，保留 300ms 防抖、响应序号、objectURL 回收和 `<卡名>_对局.png` 导出。

大卡临时修改只刷新大卡；小卡修改只刷新小卡；普通卡图编辑可按现有调度同时刷新相关预览。所有 setter 不调用 `noteEdit`、不改 `cDirty`。

- [ ] **Step 6: 验证并提交**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_web.py tests/test_web_projects.py`
Run: `node --check bwpdiy/web/static/editor-core.js && node --check bwpdiy/web/static/editor-cards.js && node --check bwpdiy/web/static/editor-battle.js && node --check bwpdiy/web/static/editor-main.js`

```bash
git add bwpdiy/web/static tests/test_web.py
git commit -m "feat: 对局临时预览并入制作页"
git push
```

### Task 4: 文档、全量验证与预览构建

**Files:**
- Modify: `AGENTS.md`, `README.md`, `docs/integration.md`, `docs/terminology.md`
- Modify: `docs/superpowers/specs/2026-09-14-bwpdiy-design.md`, `docs/superpowers/specs/2026-12-03-field-portrait-design.md`
- Modify: `bwpdiy/changelog.py`
- Create: `releases/BWPDIY-v2.1.0.exe`

- [ ] **Step 1: 同步文档与更新说明**

说明两主 tab、制作页三类预览、临时状态生命周期和新布局段；`render_field_portrait` 示例改读 `幻境小图`，记录无橙色高光和可选 `info`。2.1.0 首条加入加粗默认布局变更提示。

- [ ] **Step 2: 全量验证与差异精简**

Run: `git diff --check`
Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q`
检查没有残留 `tab-battle/#battle`、幻境读取协战布局或小图颜色参数；不删除校验、安全和响应防乱序代码。

- [ ] **Step 3: 构建并实际冒烟**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe scripts/build_exe.py`
用隔离 HOME 和临时 exe 目录启动，验证 2.1.0、制作页无独立 battle tab、幻境布局接口、entity 预览和正常退出；读取实际幻境 PNG 检查无橙色高光。校验 SHA256 后删除本地 `.sha256`，不发布 Release。

- [ ] **Step 4: 提交文档并汇报**

```bash
git add AGENTS.md README.md docs bwpdiy/changelog.py
git commit -m "docs: 同步制作页整合预览设计"
git push
```
