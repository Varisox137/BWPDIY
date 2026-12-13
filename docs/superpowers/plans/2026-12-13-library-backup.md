# Library Backup Interchange Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为 BWPDIY 2.2.0 增加桌面与官方在线版当前作品/完整卡库备份及合并导入，桌面原生数据往返无损。

**Architecture:** 新建 `store/backup.py` 负责 schema 1/2/3 转换、图片封装和事务式合并；FastAPI 只负责请求大小、布局校验和下载响应。在线 `library.js` 增加 schema 3 与独立作品的纯函数互转，继续复用既有 IndexedDB 合并导入。桌面新增独立经典脚本处理三个备份控件。

**Tech Stack:** Python 3.12、Pillow、PyYAML、FastAPI、浏览器 IndexedDB、无构建经典 JavaScript、pytest、Node 纯函数测试。

## Global Constraints

- 当前作品使用 schema 1；完整卡库使用 `format=bwpdiy-library, schema=3`；旧 schema 1/2 必须继续可导入。
- 导入不得覆盖既有项目或机制；同名项目、冲突 ID、重名机制按设计重命名或重编号。
- JSON 最大 200 MiB，单图片最大 64 MiB，图片仅 png/jpg/jpeg/webp 且必须完整解码并符合 `ARTWORK_MAX_PIXELS`。
- 桌面 render/store/web 分层不变，不新增依赖，不引入第三方二次开发版字段，不改变 BWPro render API。
- 在线作品、卡图、布局不得上传服务器；桌面本地 API 保留 Host、跨站写和全局写锁。
- 前端保持经典脚本；新增 `editor-backup.js` 在 tutorial 后、main 前加载，并同步 AGENTS 与测试脚本顺序。
- 测试命令：`PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q`；迭代期只跑受影响测试。
- 中文 conventional commit，每次提交后 push；版本统一为 2.2.0。

---

### Task 1: 原生 schema 3 导出与单作品转换

**Files:**
- Create: `bwpdiy/store/backup.py`
- Create: `tests/test_backup.py`
- Modify: `bwpdiy/store/__init__.py`

**Interfaces:**
- Produces: `export_card_work(library: Path, project: str, data: dict) -> tuple[dict, int]`，返回 JSON 可序列化 schema 1 与缺图数。
- Produces: `export_mechanism_work(project: str, data: dict) -> dict`。
- Produces: `export_library_backup(library: Path, layouts: dict) -> tuple[dict, int]`，返回 schema 3 与缺图数。
- 图片 JSON 形式为 `{project, path, name, bytes}`，`bytes` 是 base64 字符串；单作品使用 `{name, path, bytes}`。

- [ ] **Step 1: 写失败测试**，建立含项目元数据、两个卡牌版本、共享卡图/布局/头像参数、非全局机制和 1×1 PNG 的临时库，断言导出结构及转换：

```python
backup, missing = export_library_backup(library, layouts)
assert backup["format"] == "bwpdiy-library" and backup["schema"] == 3
assert backup["projects"][0]["id"] == "051"
assert len(backup["projects"][0]["cards"]) == 2
assert len(backup["images"]) == 1
assert base64.b64decode(backup["images"][0]["bytes"]) == png_bytes
work, missing = export_card_work(library, "测试项目", latest_card)
assert work["schema"] == 1 and work["state"]["tab"] == "card"
assert work["state"]["card"]["auto_layout"] is True
assert work["state"]["artwork"]["offset_x"] == 7
assert export_mechanism_work("测试项目", mech)["state"]["mechanism"] == mech
```

- [ ] **Step 2: 验证测试失败**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest tests/test_backup.py -q`
Expected: `ModuleNotFoundError: bwpdiy.store.backup`。

- [ ] **Step 3: 实现导出**，使用 `_read_yaml` 只跳过损坏文件还是拒绝整库必须明确：本功能选择拒绝损坏 YAML，防止备份静默缺卡；实现时通过 `load_card/load_project` 读取。图片路径必须解析到项目 `images/` 内且不是 symlink；项目外引用不读取并计缺图。核心形状：

```python
def export_library_backup(library, layouts):
    projects, images, missing = [], [], 0
    image_cache = {}
    for name in list_projects(library):
        meta = load_project(library, name)
        records = list_cards(library, name)
        cards = [load_card(library, name, version["stem"])
                 for group in records["shikigami"] + records["cards"]
                 for version in group["versions"]]
        projects.append({"name": name, "id": meta["id"],
                         "release_date": meta["release_date"], "cards": cards})
        # 每个 artwork.images 条目调用同一 _pack_image；按 (project, path) 复用记录。
    mechanisms = [load_mechanism(library, version["stem"])
                  for group in list_mechanisms(library) for version in group["versions"]]
    return {"format": "bwpdiy-library", "schema": 3,
            "projects": projects, "mechanisms": mechanisms,
            "images": images, "layouts": {"schema": 1, "layouts": layouts}}, missing
```

- [ ] **Step 4: 运行导出测试**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest tests/test_backup.py -q`
Expected: 导出用例 PASS。

- [ ] **Step 5: 提交并推送**

```bash
git add bwpdiy/store/backup.py bwpdiy/store/__init__.py tests/test_backup.py
git commit -m "feat(备份): 导出原生作品与卡库"
git push
```

### Task 2: schema 1/2/3 校验与事务式合并导入

**Files:**
- Modify: `bwpdiy/store/backup.py`
- Modify: `bwpdiy/store/__init__.py`
- Test: `tests/test_backup.py`

**Interfaces:**
- Produces: `import_library_backup(library: Path, source: dict, *, layout_path: Path | None = None, apply_layout: bool = False) -> dict`。
- 返回 `{projects, cards, mechanisms, renamed_projects, reassigned_ids, renamed_mechanisms, missing_layout, selection}`；`selection={project,stem,mechanism}`。
- 内部统一为 `{projects:[{name,id,release_date,cards}], mechanisms, images:{(project,path):bytes}, layouts}`。

- [ ] **Step 1: 写失败测试**，覆盖原生往返、重复导入、旧在线 schema 1/2、布局选择和失败回滚：

```python
first = import_library_backup(target, backup, layout_path=layout_path, apply_layout=True)
assert first["projects"] == 1 and first["cards"] == 2 and first["mechanisms"] == 1
second = import_library_backup(target, backup)
assert second["renamed_projects"] == 1
assert len(list_projects(target)) == 2
assert load_card(target, first["selection"]["project"],
                 first["selection"]["stem"])["artwork"] == latest_card["artwork"]
with pytest.raises(StoreError):
    import_library_backup(target, {"schema": 99})
assert len(list_projects(target)) == 2
```

另测 schema 1 的 `auto_layout=false → text_layout=off`，schema 2 每作品生成唯一图片文件名，以及 `../evil.png`、非法 base64、伪造 PNG、未知 schema 均在任何项目创建前拒绝。

- [ ] **Step 2: 验证导入测试失败**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest tests/test_backup.py -q`
Expected: 导出用例通过，导入用例因函数不存在或断言失败。

- [ ] **Step 3: 实现严格解码与图片校验**。schema 3 仅接受规定结构；项目/卡牌/机制/图片列表设置上限 1000/100000/10000/100000，单图 base64 按 64 MiB 限长。图片用 `Image.open(BytesIO(raw)); img.load()` 全量解码并检查 `ARTWORK_MAX_PIXELS` 的等价 6400 万常量（store 不 import render）。schema 1/2 每个 work 生成 `work-<序号>.<ext>`，防止同项目 `artwork.png` 相互覆盖。

- [ ] **Step 4: 实现合并事务**。所有结构、版本日期重复、schema 和引用先校验；每个项目新建唯一目录，按主要式神、其他卡排序，并按 `(旧 id, name)` 分组保存。冲突组清空 ID 后由 `save_card` 自动分配，首版保存后的实际 ID 同步到后续版本。多版本 stem 使用 `<id>@<version_date>`。机制组重名整体改名，非全局项目引用改用最终项目名。异常时删除本次新机制与新项目，并恢复布局旧字节：

```python
created_projects, created_mechanisms = [], []
old_layout = layout_path.read_bytes() if layout_path and layout_path.is_file() else None
try:
    # 创建新项目、保存卡牌、保存机制，最后 atomic_write_bytes(layout_path, ...)
    pass
except BaseException:
    for stem in created_mechanisms:
        delete_mechanism(library, stem)
    for project in created_projects:
        delete_project(library, project)
    if layout_path and apply_layout and layouts is not None:
        _restore_layout(layout_path, old_layout)
    raise
```

- [ ] **Step 5: 运行备份模块全部测试**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest tests/test_backup.py tests/test_store.py -q`
Expected: PASS；重点核对共享字段传播没有把旧版本覆盖成同一日期。

- [ ] **Step 6: 提交并推送**

```bash
git add bwpdiy/store/backup.py bwpdiy/store/__init__.py tests/test_backup.py
git commit -m "feat(备份): 合并导入三版卡库格式"
git push
```

### Task 3: 桌面备份 API

**Files:**
- Modify: `bwpdiy/web/app.py`
- Test: `tests/test_backup.py`

**Interfaces:**
- `POST /api/backup/work`，body：`{kind:"card",project,stem,data}` 或 `{kind:"mechanism",stem,data}`。
- `GET /api/backup/library`，返回 schema 3 附件；缺图数放 `X-BWPDIY-Missing-Images`。
- `POST /api/backup/import?apply_layout=0|1`，body 为原始 JSON，返回 Task 2 的统计。

- [ ] **Step 1: 写 API 失败测试**，用 `TestClient` 导出未保存卡名、下载完整库、导入并检查新列表：

```python
response = client.post("/api/backup/work", json={
    "kind": "card", "project": "测试项目", "stem": stem,
    "data": {**saved, "name": "未保存名称"}})
assert response.status_code == 200
assert response.json()["state"]["card"]["name"] == "未保存名称"
assert "attachment" in response.headers["content-disposition"]
full = client.get("/api/backup/library")
assert full.json()["schema"] == 3
imported = client.post("/api/backup/import?apply_layout=1", content=full.content,
                       headers={"Content-Type": "application/json"})
assert imported.status_code == 200 and imported.json()["projects"] == 1
```

另测无效 JSON 422、未知版本 422、非法选择 404、导入错误不留新项目；请求体限长通过注入较小测试常量或直接构造超限 mock 验证，避免真的分配 200 MiB。

- [ ] **Step 2: 验证 API 测试失败**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest tests/test_backup.py -q`
Expected: 404。

- [ ] **Step 3: 提取并复用布局写入校验**。把 `put_layout` 中形状校验和原子写分别整理为 `_validate_layout_payload(data)` 与 `_write_layout(path, data)`，原接口行为不变；导入仅在有布局且 `apply_layout=1` 时调用。原始 body 超过 `200 * 1024 * 1024` 返回 413，JSON 解析失败返回 422。下载使用固定 ASCII 文件名，避免 Content-Disposition 非 ASCII 兼容问题。

- [ ] **Step 4: 运行 API 与既有 Web 项目测试**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest tests/test_backup.py tests/test_web_projects.py -q`
Expected: PASS。

- [ ] **Step 5: 提交并推送**

```bash
git add bwpdiy/web/app.py tests/test_backup.py
git commit -m "feat(备份): 提供桌面备份接口"
git push
```

### Task 4: 在线 schema 3 互转

**Files:**
- Modify: `prototype/pyodide/library.js`
- Modify: `prototype/pyodide/sw.js`
- Test: `tests/test_pyodide_prototype.py`

**Interfaces:**
- `BWPDiyLibrary.makeLibraryBackup(works, layouts) -> schema 3 object`，图片 bytes 在内存中仍为 ArrayBuffer。
- `BWPDiyLibrary.encodeBackup(source)` 新增 schema 3 base64 编码，不改变 schema 1/2 输出。
- `BWPDiyLibrary.decodeBackup(source)` 对 schema 3 返回既有 `{schema:2,works,layouts,applyLayouts:true}`，供 `importBackupFile` 无分支复用。

- [ ] **Step 1: 写 Node 失败测试**，以真实 `blankUiState` 形状构造作品，执行：

```javascript
const native = lib.makeLibraryBackup([cardWork, mechanismWork], {schema: 1, layouts: {机制: {}}});
assert(native.schema === 3 && native.format === 'bwpdiy-library');
const encoded = lib.encodeBackup(native);
assert(typeof encoded.images[0].bytes === 'string');
const decoded = lib.decodeBackup(encoded);
assert(decoded.works.length === 2 && decoded.applyLayouts === true);
assert(decoded.works[0].artwork.bytes instanceof ArrayBuffer);
assert(decoded.works[0].state.card.name === cardWork.state.card.name);
```

同时断言旧 schema 1/2 fixture 仍通过，schema 3 超过 1000 个转换作品时报错，卡图原生变换与 `auto_layout/text_layout` 映射一致。

- [ ] **Step 2: 验证 Node 测试失败**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest tests/test_pyodide_prototype.py -q`
Expected: 新用例失败，既有用例不受波及。

- [ ] **Step 3: 实现纯函数互转**。在线导出按 work 序号生成唯一 `work-N.ext`；机制缺省转为所属项目非全局机制。schema 3 导入逐版本生成独立 work，恢复 `state.card/artwork/portrait/mechanism`，图片路径统一为 `artwork.<ext>` 以满足既有白名单。`exportFullLibrary` 改调用 `makeLibraryBackup`，`importBackupFile` 保持合并、重建 UUID 和布局确认逻辑。

- [ ] **Step 4: 更新缓存并运行在线测试**

`RESOURCE_CACHE` 从 v27 升为 v28；本任务不改运行时 ZIP。若随后版本号进入运行时包，再统一把 `RUNTIME_CACHE` 从 v9 升为 v10。

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest tests/test_pyodide_prototype.py -q`
Expected: PASS。

- [ ] **Step 5: 提交并推送**

```bash
git add prototype/pyodide/library.js prototype/pyodide/sw.js tests/test_pyodide_prototype.py
git commit -m "feat(备份): 在线卡库支持互通格式"
git push
```

### Task 5: 桌面备份控件与真实浏览器验收

**Files:**
- Create: `bwpdiy/web/static/editor-backup.js`
- Modify: `bwpdiy/web/static/editor.html`
- Modify: `bwpdiy/web/static/editor.css`
- Modify: `tests/test_web.py`
- Modify: `tests/test_pyodide_prototype.py`
- Modify: `AGENTS.md`

**Interfaces:**
- 控件 ID：`c-export-work`、`c-export-library`、`c-import-backup`、`c-backup-file`。
- 复用 `formData/mechForm/curProject/curCard/curMech`、`hasUnsavedChanges()`、`confirmDiscard()`、`loadProjects/loadMechs/selectMech` 与 `parseErrorDetail`。

- [ ] **Step 1: 写结构与交互失败测试**，断言三个按钮、隐藏 JSON 文件框和新脚本顺序存在；Node 拼接真实脚本后 stub fetch/URL/confirm，验证当前卡牌导出 body 含未保存名称、无选择不导出、脏数据阻止整库导出、schema 3 导入带 `apply_layout=1`。

- [ ] **Step 2: 验证前端测试失败**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest tests/test_web.py -q`
Expected: 新断言找不到控件或脚本。

- [ ] **Step 3: 实现三个控件**。当前作品按卡牌/机制选择 POST；完整卡库有任一未保存修改时提示先保存；导入先读取并解析 JSON，确认合并和布局覆盖后 POST 原始文本。下载统一创建 Blob URL 并及时 revoke。成功后刷新项目/机制列表，按 `selection` 选中首个导入项；失败只显示错误，不改变当前选择。教程模式禁止写操作，按钮沿用全局写锁。

- [ ] **Step 4: 运行前端测试并进行真实浏览器验收**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest tests/test_web.py tests/test_pyodide_prototype.py -q`
Expected: PASS。

使用 `webapp-testing` 启动隔离 library/HOME 的开发服务，在 1440×900 浏览器中：新建临时项目与两版本卡牌→导出当前作品→导出完整卡库→重复导入→确认项目副本、版本数、卡图预览和布局→检查 console/pageerror/失败请求。测试文件和截图仅放 `.smoke/`。在线版用临时浏览器上下文验证 schema 3 导出/导入，不触碰正式草稿。

- [ ] **Step 5: 提交并推送**

```bash
git add bwpdiy/web/static/editor-backup.js bwpdiy/web/static/editor.html bwpdiy/web/static/editor.css tests/test_web.py tests/test_pyodide_prototype.py AGENTS.md
git commit -m "feat(备份): 增加桌面导入导出入口"
git push
```

### Task 6: 2.2.0 文档、全量验证与构建

**Files:**
- Modify: `bwpdiy/__init__.py`
- Modify: `bwpdiy/changelog.py`
- Modify: `pyproject.toml`
- Modify: `uv.lock`
- Modify: `README.md`
- Modify: `AGENTS.md`
- Modify: `docs/online-security.md`
- Modify: `prototype/pyodide/index.html`
- Modify: `prototype/pyodide/sw.js`

- [ ] **Step 1: 更新版本与说明**。三处版本改为 2.2.0，`uv lock` 刷新锁文件；changelog 首条说明当前作品/整库备份，第二条说明 schema 1/2 兼容和合并导入，第三条说明官方在线互通。README 只保留当前能力，不堆历史。在线帮助说明整库 schema 3 和桌面版本组转换边界。`RUNTIME_CACHE` 因包版本变化升 v10，`RESOURCE_CACHE` 保持本批次统一后的 v28。

- [ ] **Step 2: 做精简与安全复查**。检查没有第三方 `_art/schemaVersion` 适配、没有新依赖、没有 render→store/web 反向依赖、没有读取项目外图片、没有导入部分写入；删除重复转换和重复测试，不删路径、图片、schema 与回滚断言。

- [ ] **Step 3: 全量验证**

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q`
Expected: 全量 PASS。

Run: `PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe scripts/build_exe.py`
Expected: 生成 `releases/BWPDIY-v2.2.0.exe` 和 SHA256，包内版本与 UTC 构建时间正确。

- [ ] **Step 4: 打包版真实往返**。从 exe 所在隔离目录启动，使用临时 library 与 HOME，完成当前作品和完整卡库导出→重复导入→预览/版本/图片检查→正常退出；核对日志没有异常，远端发布是否执行由用户另行确认。

- [ ] **Step 5: 提交并推送**

```bash
git add bwpdiy/__init__.py bwpdiy/changelog.py pyproject.toml uv.lock README.md AGENTS.md docs/online-security.md prototype/pyodide/index.html prototype/pyodide/sw.js
git commit -m "chore(发布): 准备2.2.0备份互通版本"
git push
```
