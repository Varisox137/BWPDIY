"""作品/卡库备份格式与合并导入测试；全部使用临时 library，不触碰真实创作数据。"""

import base64
import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from bwpdiy.web.app import create_app
from bwpdiy.store import (
    create_project,
    list_cards,
    list_projects,
    load_card,
    load_mechanism,
    save_card,
    save_mechanism,
)
from bwpdiy.store.backup import (
    export_card_work,
    export_library_backup,
    export_mechanism_work,
    import_library_backup,
)
from bwpdiy.store.projects import StoreError


def _png_bytes() -> bytes:
    output = BytesIO()
    Image.new("RGBA", (2, 3), (20, 40, 60, 255)).save(output, "PNG")
    return output.getvalue()


@pytest.fixture()
def source_library(tmp_path: Path) -> Path:
    library = tmp_path / "source"
    create_project(library, "测试项目", "051", "20261201")
    images = library / "测试项目" / "images"
    images.mkdir(parents=True, exist_ok=True)
    (images / "shared.png").write_bytes(_png_bytes())
    artwork = {"images": [{"path": "shared.png", "offset_x": 7, "offset_y": 8,
                           "scale": 1.25, "rotate": 3}]}
    shikigami = {
        "type": "式神", "name": "测试式神", "id": "105101", "faction": "红莲",
        "power": 3, "health": 4, "version_date": "20261201",
        "artwork": deepcopy(artwork),
        "portrait": {"offset_y": 9, "scale": 1.1, "frame": True},
        "entity_art": {"offset_x": 4, "offset_y": -2, "scale": 1.5, "rotate": 15},
        "layout": {"elements": {"name": {"offset": [1, 2]}}},
    }
    save_card(library, "测试项目", "105101@20261201", shikigami)
    newer = {**shikigami, "power": 4, "version_date": "20261202"}
    save_card(library, "测试项目", "105101@20261202", newer)
    battle = {
        "type": "战斗", "name": "测试斩", "id": "10510101", "shikigami": "测试式神",
        "level": 2, "rarity": "R", "power+": 1, "shield+": -1,
        "description": "测试描述。", "version_date": "20261202",
        "artwork": deepcopy(artwork),
    }
    save_card(library, "测试项目", "10510101", battle)
    save_mechanism(library, "测试机制", {
        "name": "测试机制", "frame": "skill", "text": "测试机制描述。",
        "global": False, "project": "测试项目", "shikigami": "测试式神",
        "version_date": "20261201",
    })
    return library


def _latest_card(library: Path) -> dict:
    return load_card(library, "测试项目", "105101@20261202")


def test_export_native_library_and_current_work(source_library: Path):
    layouts = {"机制": {"font_size": 20}, "对局式神": {"version": 2}}
    backup, missing = export_library_backup(source_library, layouts)

    assert missing == 0
    assert backup["format"] == "bwpdiy-library" and backup["schema"] == 3
    assert backup["projects"][0]["id"] == "051"
    assert backup["projects"][0]["release_date"] == "20261201"
    assert len(backup["projects"][0]["cards"]) == 3
    assert len(backup["mechanisms"]) == 1
    assert len(backup["images"]) == 1
    assert base64.b64decode(backup["images"][0]["bytes"]) == _png_bytes()
    assert backup["layouts"] == {"schema": 1, "layouts": layouts}

    latest = _latest_card(source_library)
    work, missing = export_card_work(source_library, "测试项目", latest)
    assert missing == 0
    assert work["schema"] == 1 and work["project"] == "测试项目"
    assert work["state"]["tab"] == "card"
    assert work["state"]["card"]["name"] == "测试式神"
    assert work["state"]["card"]["auto_layout"] is True
    assert "artwork" not in work["state"]["card"]
    assert work["state"]["artwork"]["offset_x"] == 7
    assert work["state"]["portrait"]["offset_y"] == 9
    assert work["state"]["entity_art"] == latest["entity_art"]
    assert "entity_art" not in work["state"]["card"]
    assert base64.b64decode(work["artwork"]["bytes"]) == _png_bytes()

    mechanism = load_mechanism(source_library, "测试机制")
    mech_work = export_mechanism_work("测试项目", mechanism)
    assert mech_work["state"]["tab"] == "mechanism"
    assert mech_work["state"]["mechanism"] == mechanism
    assert mech_work["artwork"] is None


def test_export_rejects_unreadable_card(source_library: Path):
    path = source_library / "测试项目" / "cards" / "broken.yaml"
    path.write_text("not: [valid", encoding="utf-8")
    with pytest.raises(StoreError, match="卡牌文件不是合法的 yaml"):
        export_library_backup(source_library, {"机制": {"font_size": 20}})


def test_native_roundtrip_and_repeat_import_do_not_overwrite(source_library: Path, tmp_path: Path):
    layouts = {"机制": {"font_size": 20}}
    backup, _ = export_library_backup(source_library, layouts)
    target = tmp_path / "target"
    layout_path = tmp_path / "home" / "layout.json"

    first = import_library_backup(target, backup, layout_path=layout_path, apply_layout=True)
    assert first["projects"] == 1 and first["cards"] == 3 and first["mechanisms"] == 1
    assert first["renamed_projects"] == 0 and first["reassigned_ids"] == 0
    selected = first["selection"]
    restored = load_card(target, selected["project"], selected["stem"])
    assert restored == _latest_card(source_library)
    assert json.loads(layout_path.read_text(encoding="utf-8")) == layouts
    assert (target / "测试项目" / "images" / "shared.png").read_bytes() == _png_bytes()
    assert load_mechanism(target, "测试机制")["project"] == "测试项目"

    second = import_library_backup(target, backup)
    assert second["renamed_projects"] == 1
    assert second["reassigned_ids"] == 2
    assert second["renamed_mechanisms"] == 1
    assert list_projects(target) == ["测试项目", "测试项目 2"]
    assert load_card(target, "测试项目", selected["stem"]) == restored
    copied = load_card(target, "测试项目 2", second["selection"]["stem"])
    assert copied["id"] != restored["id"] and copied["name"] == restored["name"]
    assert copied["artwork"] == restored["artwork"]
    copied_mech = load_mechanism(target, second["selection"]["mechanism"])
    assert copied_mech["project"] == "测试项目 2"


def test_schema1_and_schema2_online_works_import(source_library: Path, tmp_path: Path):
    latest = _latest_card(source_library)
    work, _ = export_card_work(source_library, "测试项目", latest)
    work["state"]["card"]["auto_layout"] = False
    work["state"]["card"]["text_font_size"] = 18
    battle = load_card(source_library, "测试项目", "10510101")
    other, _ = export_card_work(source_library, "测试项目", battle)
    source = {"schema": 2, "current_id": "a", "works": [work, other], "layouts": None}

    target = tmp_path / "target"
    result = import_library_backup(target, source)
    assert result["projects"] == 1 and result["cards"] == 2
    groups = list_cards(target, "测试项目")
    restored_shiki = load_card(target, "测试项目", groups["shikigami"][0]["stem"])
    restored_battle = load_card(target, "测试项目", groups["cards"][0]["stem"])
    assert restored_shiki["text_layout"] == "off" and restored_shiki["text_font_size"] == 18
    assert restored_shiki["entity_art"] == latest["entity_art"]
    first_path = restored_shiki["artwork"]["images"][0]["path"]
    second_path = restored_battle["artwork"]["images"][0]["path"]
    assert first_path != second_path
    assert (target / "测试项目" / "images" / first_path).read_bytes() == _png_bytes()
    assert (target / "测试项目" / "images" / second_path).read_bytes() == _png_bytes()


def test_schema2_normalizes_online_ui_fields(source_library: Path, tmp_path: Path):
    work, _ = export_card_work(source_library, "测试项目", _latest_card(source_library))
    work["state"]["card"].update({
        "version_date": "2026-12-20", "shikigami1": "", "shikigami2": "",
        "level": "0", "power": "3", "health": "4", "faction_style": "2",
        "inline_faction_style": "",
    })
    other, _ = export_card_work(
        source_library, "测试项目", load_card(source_library, "测试项目", "10510101"))
    other["state"]["card"].update({
        "version_date": "2026-12-21", "shikigami1": "", "shikigami2": "",
        "level": "2", "faction": "红莲", "faction_style": "2", "power": "99", "health": "99",
    })
    other["state"]["portrait"] = {"offset_y": "0", "scale": "1"}
    source = {"schema": 2, "works": [work, other], "layouts": None}
    target = tmp_path / "target"
    result = import_library_backup(target, source)
    assert result["cards"] == 2
    groups = list_cards(target, "测试项目")
    restored_shiki = load_card(target, "测试项目", groups["shikigami"][0]["stem"])
    restored_battle = load_card(target, "测试项目", groups["cards"][0]["stem"])
    assert restored_shiki["version_date"] == "20261220"
    assert restored_shiki["power"] == 3 and restored_shiki["health"] == 4
    assert "faction_style" not in restored_shiki and "level" not in restored_shiki
    assert "shikigami1" not in restored_shiki and "shikigami2" not in restored_shiki
    assert "inline_faction_style" not in restored_shiki
    assert restored_battle["version_date"] == "20261221" and restored_battle["level"] == 2
    for field in ("faction", "faction_style", "power", "health", "shikigami1", "shikigami2", "portrait"):
        assert field not in restored_battle


def test_schema1_mechanism_creates_empty_project(source_library: Path, tmp_path: Path):
    work = export_mechanism_work("测试项目", load_mechanism(source_library, "测试机制"))
    work["state"]["mechanism"].update({"badge": "", "chars_per_line": "12"})
    result = import_library_backup(tmp_path / "target", work)
    assert result["projects"] == 1 and result["cards"] == 0 and result["mechanisms"] == 1
    assert result["dropped_mech_shikigami"] == 1
    restored = load_mechanism(tmp_path / "target", "测试机制")
    assert restored["project"] == "测试项目" and "shikigami" not in restored
    assert restored["chars_per_line"] == 12 and "badge" not in restored


@pytest.mark.parametrize("mutation", ["schema", "base64", "image", "path"])
def test_invalid_backup_is_rejected_without_writes(source_library: Path, tmp_path: Path, mutation: str):
    backup, _ = export_library_backup(source_library, {"机制": {"font_size": 20}})
    if mutation == "schema":
        backup["schema"] = 99
    elif mutation == "base64":
        backup["images"][0]["bytes"] = "!!!"
    elif mutation == "image":
        backup["images"][0]["bytes"] = base64.b64encode(b"not an image").decode("ascii")
    else:
        backup["images"][0]["path"] = "../evil.png"
    target = tmp_path / "target"
    with pytest.raises(StoreError):
        import_library_backup(target, backup)
    assert list_projects(target) == []


def test_import_failure_rolls_back_new_content(source_library: Path, tmp_path: Path, monkeypatch):
    backup, _ = export_library_backup(source_library, {"机制": {"font_size": 20}})
    target = tmp_path / "target"
    layout_path = tmp_path / "layout.json"
    layout_path.write_text('{"old": true}', encoding="utf-8")

    import bwpdiy.store.backup as backup_module
    real_save_card = backup_module.save_card
    calls = 0

    def fail_second(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise StoreError("模拟保存失败")
        return real_save_card(*args, **kwargs)

    monkeypatch.setattr(backup_module, "save_card", fail_second)
    with pytest.raises(StoreError, match="模拟保存失败"):
        import_library_backup(target, backup, layout_path=layout_path, apply_layout=True)
    assert list_projects(target) == []
    assert json.loads(layout_path.read_text(encoding="utf-8")) == {"old": True}


def test_export_does_not_follow_image_symlink(source_library: Path, tmp_path: Path):
    image = source_library / "测试项目" / "images" / "shared.png"
    external = tmp_path / "external.png"
    external.write_bytes(_png_bytes())
    image.unlink()
    try:
        image.symlink_to(external)
    except OSError as exc:
        pytest.skip(f"当前环境不能创建符号链接：{exc}")
    backup, missing = export_library_backup(source_library, {"机制": {"font_size": 20}})
    assert missing == 3
    assert backup["images"] == []


@pytest.fixture()
def client(web_assets_dir, source_library):
    return TestClient(create_app(web_assets_dir, library_dir=source_library))


def test_backup_api_exports_current_unsaved_work_and_library(client):
    source_library = Path(client.app.state.library_dir)
    saved = _latest_card(source_library)
    response = client.post("/api/backup/work", json={
        "kind": "card", "project": "测试项目", "stem": "105101@20261202",
        "data": {**saved, "name": "未保存名称"},
    })
    assert response.status_code == 200
    assert response.json()["state"]["card"]["name"] == "未保存名称"
    assert "attachment" in response.headers["content-disposition"]

    mechanism = load_mechanism(source_library, "测试机制")
    response = client.post("/api/backup/work", json={
        "kind": "mechanism", "stem": "测试机制", "data": mechanism,
    })
    assert response.status_code == 200
    assert response.json()["state"]["mechanism"]["name"] == "测试机制"

    full = client.get("/api/backup/library")
    assert full.status_code == 200 and full.json()["schema"] == 3
    assert full.headers["x-bwpdiy-missing-images"] == "0"
    imported = client.post("/api/backup/import?apply_layout=1", content=full.content,
                           headers={"Content-Type": "application/json"})
    assert imported.status_code == 200, imported.text
    assert imported.json()["projects"] == 1
    assert imported.json()["renamed_projects"] == 1
    assert "测试项目 2" in client.get("/api/projects").json()


def test_backup_api_rejects_invalid_requests_without_writes(client, monkeypatch):
    before = client.get("/api/projects").json()
    response = client.post("/api/backup/import", content=b"not json",
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    response = client.post("/api/backup/import", json={"schema": 99})
    assert response.status_code == 422
    response = client.post("/api/backup/work", json={
        "kind": "card", "project": "测试项目", "stem": "不存在", "data": {}})
    assert response.status_code == 404
    assert client.get("/api/projects").json() == before

    import bwpdiy.web.app as web_app
    monkeypatch.setattr(web_app, "MAX_BACKUP_BYTES", 10)
    response = client.post("/api/backup/import", content=b"01234567890",
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 413
    assert client.get("/api/projects").json() == before


def test_backup_api_accepts_empty_sparse_layout(client):
    full = client.get("/api/backup/library").json()
    full["layouts"] = {"schema": 1, "layouts": {}}
    response = client.post("/api/backup/import?apply_layout=1", json=full)
    assert response.status_code == 200, response.text
    path = Path.home() / ".bwpdiy" / "layout.json"
    assert json.loads(path.read_text(encoding="utf-8")) == {}


def test_backup_api_invalid_layout_rolls_back_import(client):
    full = client.get("/api/backup/library").json()
    full["layouts"] = {"schema": 1, "layouts": {"对局式神": {"version": 1}}}
    before = client.get("/api/projects").json()
    response = client.post("/api/backup/import?apply_layout=1", json=full)
    assert response.status_code == 422
    assert client.get("/api/projects").json() == before


def _single_mechanism_backup(name="foo", project="foo", text="NEW"):
    return {"format": "bwpdiy-library", "schema": 3,
            "projects": [{"name": project, "id": "", "release_date": "", "cards": []}],
            "mechanisms": [{"name": name, "frame": "skill", "text": text,
                            "global": True, "version_date": "20261201"}],
            "images": [], "layouts": None}


def test_import_casefold_conflicts_preserve_existing_project_and_mechanism(tmp_path: Path):
    target = tmp_path / "target"
    create_project(target, "Foo")
    save_mechanism(target, "Foo", {"name": "Foo", "frame": "skill", "text": "OLD",
                                   "global": True, "version_date": "20261201"})
    old_bytes = (target / "mechanisms" / "Foo.yaml").read_bytes()

    result = import_library_backup(target, _single_mechanism_backup())
    assert result["renamed_projects"] == 1 and result["renamed_mechanisms"] == 1
    assert (target / "mechanisms" / "Foo.yaml").read_bytes() == old_bytes
    assert load_mechanism(target, "Foo")["text"] == "OLD"
    assert load_mechanism(target, result["selection"]["mechanism"])["text"] == "NEW"
    assert set(list_projects(target)) == {"Foo", "foo 2"}


@pytest.mark.parametrize("contents", ["not: [valid", "name: Bar\nframe: skill\nglobal: true\n"])
def test_import_mechanism_filename_conflicts_preserve_unreadable_or_mismatched_file(
        tmp_path: Path, contents: str):
    target = tmp_path / "target"
    mechanisms = target / "mechanisms"
    mechanisms.mkdir(parents=True)
    path = mechanisms / "Foo.yaml"
    path.write_text(contents, encoding="utf-8")
    old_bytes = path.read_bytes()

    result = import_library_backup(target, _single_mechanism_backup(name="Foo", project="项目"))
    assert result["renamed_mechanisms"] == 1
    assert path.read_bytes() == old_bytes
    assert load_mechanism(target, result["selection"]["mechanism"])["text"] == "NEW"


def test_import_shorthand_id_collision_is_reassigned(tmp_path: Path):
    main = {"type": "式神", "name": "主", "id": "105101", "faction": "红莲",
            "power": 3, "health": 4, "version_date": "20261201"}
    full = {"type": "战斗", "name": "全ID", "id": "10510101", "shikigami": "主",
            "level": 1, "rarity": "R", "power+": 0, "shield+": 0, "version_date": "20261201"}
    short = {**full, "name": "简写ID", "id": "01"}
    backup = {"format": "bwpdiy-library", "schema": 3,
              "projects": [{"name": "项目", "id": "051", "release_date": "",
                            "cards": [main, full, short]}],
              "mechanisms": [], "images": [], "layouts": None}
    result = import_library_backup(tmp_path / "target", backup)
    assert result["reassigned_ids"] == 1
    cards = list_cards(tmp_path / "target", "项目")["cards"]
    ids = {entry["name"]: entry["id"] for entry in cards}
    assert ids["全ID"] == "10510101"
    assert ids["简写ID"] != "10510101" and len(ids["简写ID"]) == 8


def test_reassigned_card_keeps_implicit_artwork_path(source_library: Path, tmp_path: Path):
    source = tmp_path / "implicit-source"
    create_project(source, "项目", "051")
    card = {"type": "式神", "name": "隐式图", "id": "105101", "faction": "红莲",
            "power": 3, "health": 4, "version_date": "20261201"}
    save_card(source, "项目", "105101", card)
    (source / "项目" / "images" / "105101.png").write_bytes(_png_bytes())
    backup, _ = export_library_backup(source, {"机制": {"font_size": 20}})

    target = tmp_path / "target"
    create_project(target, "已有", "052")
    save_card(target, "已有", "105101", {**card, "name": "占用"})
    result = import_library_backup(target, backup)
    restored = load_card(target, "项目", result["selection"]["stem"])
    assert restored["id"] != "105101"
    assert restored["artwork"]["images"][0]["path"] == "105101.png"
    assert (target / "项目" / "images" / "105101.png").read_bytes() == _png_bytes()


def test_schema1_native_artwork_is_rebuilt_from_ui_state(source_library: Path, tmp_path: Path):
    work, _ = export_card_work(source_library, "测试项目", _latest_card(source_library))
    work["state"]["card"]["artwork"] = {"images": [{"path": "../evil.png"}]}
    work["state"]["artwork"] = {}
    work["artwork"] = None
    result = import_library_backup(tmp_path / "target", work)
    restored = load_card(tmp_path / "target", "测试项目", result["selection"]["stem"])
    assert "artwork" not in restored
    assert not (tmp_path / "target" / "evil.png").exists()


def test_create_project_failure_is_rolled_back(source_library: Path, tmp_path: Path, monkeypatch):
    backup, _ = export_library_backup(source_library, {"机制": {"font_size": 20}})
    import bwpdiy.store.backup as backup_module
    real_create = backup_module.create_project

    def fail_after_create(*args, **kwargs):
        real_create(*args, **kwargs)
        raise StoreError("模拟建项失败")

    monkeypatch.setattr(backup_module, "create_project", fail_after_create)
    with pytest.raises(StoreError, match="模拟建项失败"):
        import_library_backup(tmp_path / "target", backup)
    assert list_projects(tmp_path / "target") == []


def test_export_rejects_project_directory_symlink(tmp_path: Path):
    library = tmp_path / "library"
    external = tmp_path / "external" / "项目"
    (external / "images").mkdir(parents=True)
    (external / "images" / "105101.png").write_bytes(_png_bytes())
    library.mkdir()
    try:
        (library / "项目").symlink_to(external, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"当前环境不能创建符号链接：{exc}")
    with pytest.raises(StoreError, match="项目目录"):
        export_library_backup(library, {"机制": {"font_size": 20}})


def test_export_rejects_empty_layouts(source_library: Path):
    with pytest.raises(StoreError, match="布局为空"):
        export_library_backup(source_library, {})


def test_library_export_shares_write_snapshot_lock(client, monkeypatch):
    import threading
    import time
    import bwpdiy.web.app as web_app

    entered = threading.Event()
    release = threading.Event()
    real_export = web_app.export_library_backup

    def slow_export(*args, **kwargs):
        entered.set()
        assert release.wait(3)
        return real_export(*args, **kwargs)

    monkeypatch.setattr(web_app, "export_library_backup", slow_export)
    with ThreadPoolExecutor(max_workers=2) as pool:
        exported = pool.submit(client.get, "/api/backup/library")
        assert entered.wait(1)
        written = pool.submit(client.post, "/api/projects", json={"name": "并发项目"})
        time.sleep(0.1)
        blocked = not written.done()
        release.set()
        assert exported.result(3).status_code == 200
        assert written.result(3).status_code == 200
    assert blocked, "整库导出期间，另一个写请求不应读到跨文件中间状态"


def test_shorthand_id_requires_numeric_six_digit_owner(tmp_path: Path):
    main = {"type": "式神", "name": "主", "id": "abcdef", "faction": "红莲",
            "power": 3, "health": 4, "version_date": "20261201"}
    short = {"type": "战斗", "name": "简写", "id": "01", "shikigami": "主",
             "level": 1, "rarity": "R", "power+": 0, "shield+": 0, "version_date": "20261201"}
    backup = {"format": "bwpdiy-library", "schema": 3,
              "projects": [{"name": "项目", "id": "", "release_date": "", "cards": [main, short]}],
              "mechanisms": [], "images": [], "layouts": None}
    result = import_library_backup(tmp_path / "target", backup)
    groups = list_cards(tmp_path / "target", "项目")["cards"]
    restored = load_card(tmp_path / "target", "项目", groups[0]["stem"])
    assert restored["id"] == "01"
