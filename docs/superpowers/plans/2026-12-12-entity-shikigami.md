# 式神小卡基础式神覆盖实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 允许觉醒牌在桌面编辑器中指定衍生式神作为对局小卡基础身材来源，同时保持卡组归属和现有 BWPro 调用不变。

**Architecture:** store 新增可选字符串 `entity_shikigami`，并在卡牌分组中附带最新力量/生命供前端同步查找。桌面表单负责选项和失效引用提示，`makeEntityState` 负责默认身材解析；渲染核心与在线版不改。

**Tech Stack:** Python 3.12、PyYAML、原生 JavaScript、Node 内置 assert、pytest。

## Global Constraints

- 设计依据：`docs/superpowers/specs/2026-12-12-entity-shikigami-design.md`。
- 缺省或空字符串跟随 `shikigami` 主式神；`entity_shikigami` 不参与卡组归属、过滤、稀有度校验、自动编号、卡图或脚注。
- 仅觉醒牌读取覆盖；法术觉醒继续叠加 `power+/health+`，其他类型保持现有计算。
- `render_card`、`render_entity`、`validate_entity_state` 和在线版不变，不修改 BWPro。
- 测试优先运行受影响文件；每次 commit 后 `git push`。

---

### Task 1: schema、衍生式神分组数据与默认身材解析

**Files:**
- Modify: `bwpdiy/store/schema.py:41-55,180-197,237-257`
- Modify: `bwpdiy/store/projects.py:417-430`
- Modify: `bwpdiy/web/static/editor-battle.js:38-75`
- Modify: `bwpdiy/web/static/editor-cards.js:1645-1675,1718-1732`
- Test: `tests/test_store.py`
- Test: `tests/test_web.py:2500-2570`

**Interfaces:**
- Consumes: 现有 `cards.shikigami` 与 `cards.cards` 分组、`makeEntityState(card)`、`syncBattleFormField(key)`。
- Produces: `cards.cards` 中衍生式神分组附 `power/health`；`makeEntityState` 能解析 `entity_shikigami`，缺失引用回退主式神；普通编辑键 `entity_shikigami` 会同步小卡默认力量/生命。

- [ ] **Step 1: 写 schema 与衍生式神分组失败测试**

在 `tests/test_store.py` 添加：

```python
def test_entity_shikigami_schema_and_derived_group_stats(lib):
    awakened = {**SPELL, "evolve": True, "entity_shikigami": "衍生式神"}
    assert validate_card(awakened) == []
    assert any("entity_shikigami" in error for error in validate_card(
        {**SPELL, "evolve": True, "entity_shikigami": 1}))
    assert any("entity_shikigami" in error and "白名单" in error
               for error in validate_card({**SHIKIGAMI, "entity_shikigami": "x"}))

    create_project(lib, "测试")
    save_card(lib, "测试", "主式神", SHIKIGAMI)
    save_card(lib, "测试", "衍生式神", {
        **SHIKIGAMI, "name": "衍生式神", "shikigami": "山风",
        "power": 2, "health": 6,
    })
    derived = next(g for g in list_cards(lib, "测试")["cards"]
                   if g["name"] == "衍生式神")
    assert (derived["power"], derived["health"]) == (2, 6)
```

- [ ] **Step 2: 写默认身材失败测试**

复制现有 `test_entity_preview_defaults` 的 Node 驱动结构，提取 `makeEntityState` 与 `syncBattleFormField`，设置：

```javascript
const cards = {
  shikigami: [{name: '主式神', power: 3, health: 4}],
  cards: [{name: '衍生式神', shikigami: '主式神', power: 2, health: 6,
           versions: [{type: '式神'}]}],
};
const card = {type: '法术', evolve: true, shikigami: '主式神',
              'power+': 2, 'health+': 2};
assert.deepStrictEqual(
  [makeEntityState(card).power, makeEntityState(card).health], [5, 6]);
assert.deepStrictEqual(
  [makeEntityState({...card, entity_shikigami: '衍生式神'}).power,
   makeEntityState({...card, entity_shikigami: '衍生式神'}).health], [4, 8]);
assert.deepStrictEqual(
  [makeEntityState({...card, entity_shikigami: '不存在'}).power,
   makeEntityState({...card, entity_shikigami: '不存在'}).health], [5, 6]);
battleEntityState = makeEntityState(card);
syncBattleFormField('entity_shikigami');
assert.deepStrictEqual(
  [battleEntityState.power, battleEntityState.health], [4, 8]);
```

最后一项驱动中的 `formData` 必须设为 `{...card, entity_shikigami: '衍生式神'}`，并保留现有测试所需常量与空 `afterEdit` 替身。

- [ ] **Step 3: 运行三个新用例确认失败**

Run:

```bash
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_store.py -k "entity_shikigami"
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_web.py -k "entity_shikigami"
```

Expected: schema 白名单/衍生分组统计与 JS 覆盖断言失败。

- [ ] **Step 4: 实现最小数据与解析改动**

- 在 `_EVOLVE_TYPES` 对应允许字段中加入 `entity_shikigami`，服务端和 JS 均只校验“存在时为字符串”；其他类型仍拒绝。
- `list_cards` 对两个子目录都启用 `include_stats=True`，使衍生式神分组携带最新力量/生命，不改版本元数据结构。
- `makeEntityState` 先找主式神；若 `entity_shikigami` 非空且不同于 `shikigami`，再在 `cards.cards` 中找 `name=覆盖名`、`shikigami=主式神`、最新 `versions[0].type='式神'` 的条目，找不到继续使用主式神。
- `syncBattleFormField` 的默认身材同步键列表加入 `entity_shikigami`。

解析结构保持：

```javascript
const main = cards.shikigami.find(e => e.name === card.shikigami) || {};
const derived = cards.cards.find(e => e.name === card.entity_shikigami
  && e.shikigami === card.shikigami
  && e.versions?.[0]?.type === '式神');
const base = card.evolve === true
  ? (derived || main)
  : card;
```

无 `entity_shikigami` 时不得执行衍生覆盖，`base` 与旧逻辑完全一致。

- [ ] **Step 5: 运行相关测试并提交**

Run:

```bash
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_store.py -k "entity_shikigami or list_cards"
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_web.py -k "entity_preview_defaults or entity_shikigami or card_stat_edits_update_entity"
```

Expected: 全部通过。

```bash
git add bwpdiy/store/schema.py bwpdiy/store/projects.py bwpdiy/web/static/editor-battle.js bwpdiy/web/static/editor-cards.js tests/test_store.py tests/test_web.py
git commit -m "feat(编辑器): 支持衍生式神小卡基础身材"
git push
```

### Task 2: 「小卡基础式神」下拉框与失效引用处理

**Files:**
- Modify: `bwpdiy/web/static/editor-cards.js:1221-1248,1438-1475`
- Test: `tests/test_web.py`

**Interfaces:**
- Consumes: Task 1 的分组数据与 `syncBattleFormField('entity_shikigami')`。
- Produces: `entityShikigamiNames(card) -> string[]` 与 `entityShikigamiRow(div)`；默认空值删除字段，主式神变化清除不再有效的覆盖并重建表单。

- [ ] **Step 1: 写下拉选项、保存值与失效回退失败测试**

用 Node 提取 `entityShikigamiNames` 和 `entityShikigamiRow`。构造主式神、同所属衍生式神、其他所属衍生式神和普通法术，断言：

```javascript
assert.deepStrictEqual(entityShikigamiNames(
  {shikigami: '主式神'}), ['主式神', '衍生式神']);
formData = {type: '法术', evolve: true, shikigami: '主式神',
            entity_shikigami: '衍生式神'};
entityShikigamiRow(div);
const select = div.children[0].children[0];
assert.deepStrictEqual(select.children.map(o => o.value),
                       ['', '主式神', '衍生式神']);
select.value = ''; select.onchange();
assert(!('entity_shikigami' in formData));
select.value = '衍生式神'; select.onchange();
assert.strictEqual(formData.entity_shikigami, '衍生式神');
assert.strictEqual(synced, 'entity_shikigami');
formData.entity_shikigami = '不存在';
entityShikigamiRow(div);
assert.strictEqual(div.children[0].children[0].value, '');
assert(div.children[0].textContent.includes('基础式神引用无效'));
```

`synced` 由 `syncBattleFormField` 替身记录；`afterEdit` 只计数。无衍生式神时另断言 `entityShikigamiNames({shikigami: '主式神'})` 只返回主式神，表单不追加该行。

- [ ] **Step 2: 运行用例确认函数缺失或行为失败**

Run:

```bash
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_web.py -k "entity_shikigami_row"
```

Expected: FAIL，新函数不存在。

- [ ] **Step 3: 实现下拉框与主式神变更清理**

- `entityShikigamiNames(card)` 返回主式神及符合条件的衍生式神名称，去重；`entityShikigamiRow` 仅在 `extOptions.marker && formData.evolve === true && names.length > 1` 时添加。
- 下拉首项值为 `''`、文本为「跟随所属式神」，其余为名称。空值删除字段，其他值写入后调用 `syncBattleFormField` 和 `afterEdit`。
- 当前覆盖无效时，下拉显示默认项，并在同行追加文本「基础式神引用无效，已按所属式神计算」；保留 `formData.entity_shikigami` 供用户修正。
- 所属式神组合框的两种编辑入口统一经过一个小助手：写 `shikigami` 后若覆盖不在新 `entityShikigamiNames` 中则删除，并调用 `afterEdit(true)` 刷新选项；小卡默认身材仍由 `syncBattleFormField('shikigami')` 更新。

- [ ] **Step 4: 运行前端相关测试并提交**

Run:

```bash
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_web.py -k "entity_shikigami or common_card_fields or shikigami"
```

Expected: 全部通过，既有「所属式神」行为不变。

```bash
git add bwpdiy/web/static/editor-cards.js tests/test_web.py
git commit -m "feat(编辑器): 增加小卡基础式神选择"
git push
```

### Task 3: 文档与端到端验收

**Files:**
- Modify: `docs/superpowers/specs/2026-12-12-entity-shikigami-design.md`
- Modify: `docs/terminology.md`
- Modify: `AGENTS.md`
- Modify: `bwpdiy/changelog.py:11-16`

**Interfaces:**
- Consumes: Tasks 1–2 的最终桌面行为。
- Produces: 2.1.2 更新说明与准确字段文档；不改变版本号、缓存版本或发布状态。

- [ ] **Step 1: 同步设计边界和用户文档**

把设计文档中“桌面与在线编辑器同步”修正为“仅桌面正式编辑器；在线版当前没有主式神默认身材推导，不新增独立路径”。术语与 AGENTS 记录：

```text
entity_shikigami：觉醒牌可选字符串，仅桌面编辑器计算小卡默认基础身材；
缺省跟随 shikigami，不改变卡组归属、卡图、脚注、渲染核心或 BWPro 调用。
```

在 2.1.2 更新说明追加：“觉醒牌可为对局小卡选择同所属的衍生式神作为基础身材来源，缺省仍跟随主式神，不影响卡组归属”。

- [ ] **Step 2: 运行受影响测试**

Run:

```bash
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q tests/test_store.py tests/test_web.py -k "entity_shikigami or list_cards or entity_preview or card_stat_edits or common_card_fields"
```

Expected: 全部通过。

- [ ] **Step 3: 真实编辑器验收**

按 `.kimi-code/skills/bwpdiy-frontend/SKILL.md` 启动隔离数据的开发服务，在真实浏览器创建主式神 3/4、衍生式神 2/6、法术觉醒 +2/+2：

1. 默认小卡为 5/6，所属式神仍为主式神。
2. 扩展功能下选择衍生式神，小卡和导出均为 4/8，卡图不变。
3. 保存并重载后覆盖仍生效；切回「跟随所属式神」恢复 5/6。
4. 主式神稀有度校验、侧栏过滤和脚注不因该字段变化。

- [ ] **Step 4: 全量验证、提交并推送**

Run:

```bash
PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q
git diff --check
```

Expected: 全量通过，工作区仅有本任务改动。

```bash
git add AGENTS.md bwpdiy/changelog.py docs/terminology.md docs/superpowers/specs/2026-12-12-entity-shikigami-design.md
git commit -m "docs(编辑器): 记录小卡基础式神字段"
git push
```

不重新打包或发布，等待用户验收后再决定。
