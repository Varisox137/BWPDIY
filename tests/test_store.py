from datetime import date
from pathlib import Path

import pytest
import yaml

from bwpdiy.store import (
    SchemaError,
    StoreError,
    create_project,
    delete_card,
    delete_mechanism,
    delete_project,
    list_cards,
    list_mechanisms,
    list_projects,
    load_card,
    load_mechanism,
    rename_project,
    save_card,
    save_mechanism,
    validate_card,
    validate_mechanism,
)

TODAY = date.today().strftime("%Y%m%d")


def with_today(card):
    """保存时 version_date 留空填当前系统日期：读回比对统一附带。"""
    return {**card, "version_date": TODAY}


def entry(stem, name, cid=None, vd=TODAY, shiki=None, stats=False, rarity="R", ctype=None):
    """单版本分组条目（list_cards/list_mechanisms 口径；stats=附式神基础值）。"""
    version = {"stem": stem, "date": vd}
    if shiki is not None or stats:
        version.update(type=ctype or ("式神" if stats else "战斗"),
                       rarity=None if stats else rarity, shikigami=shiki,
                       shikigami1=None, shikigami2=None)
    data = {"stem": stem, "name": name, "id": cid,
            "versions": [version], "count": 1,
            "shikigami": shiki, "shikigami1": None, "shikigami2": None}
    if stats:
        data.update(power=3, health=4)
    return data


def write_card_yaml(lib, project, stem, data, sub="cards"):
    path = lib / project / sub / f"{stem}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


SHIKIGAMI = {"type": "式神", "name": "山风", "faction": "红莲", "power": 3, "health": 4}
FIGHT = {
    "type": "战斗", "name": "斩", "level": 1, "rarity": "R",
    "shikigami": "山风", "power+": 1, "shield+": 1, "description": "测试。",
}
SPELL = {"type": "法术", "name": "烈", "level": 2, "rarity": "SR", "shikigami": "山风"}
FORM = {
    "type": "形态", "name": "突", "level": 2, "rarity": "SR",
    "shikigami": "山风", "power": 2, "health": 1,
}
FIELD = {"type": "幻境", "name": "鹤羽之佑", "rarity": "SSR", "shikigami": "山风", "durability": 6}
ASSIST = {"type": "协战", "name": "鸮羽共鸣", "rarity": "R", "shikigami1": "山风", "shikigami2": "薰"}


@pytest.fixture()
def lib(tmp_path):
    return tmp_path / "library"


# ---------- 项目 CRUD ----------

def test_project_id_round_trip_and_unique(lib):
    import bwpdiy.store as store

    store.create_project(lib, "甲", "051")
    store.create_project(lib, "乙")
    assert store.load_project(lib, "甲") == {"id": "051", "release_date": ""}
    assert store.load_project(lib, "乙") == {"id": "", "release_date": ""}
    with pytest.raises(StoreError, match="三位"):
        store.save_project_id(lib, "乙", "51")
    with pytest.raises(StoreError, match="已使用"):
        store.save_project_id(lib, "乙", "051")
    assert store.save_project_id(lib, "乙", "052") == "052"


def test_project_release_date_round_trip_preservation_and_validation(lib):
    import bwpdiy.store as store

    create_project(lib, "项目", "051", "20260102")
    assert store.load_project(lib, "项目") == {"id": "051", "release_date": "20260102"}
    assert store.save_project_id(lib, "项目", "052") == "052"
    assert store.load_project(lib, "项目")["release_date"] == "20260102"
    store.save_project_id(lib, "项目", "052", "")
    assert store.load_project(lib, "项目") == {"id": "052", "release_date": ""}
    for bad in ("20260230", "2026-01-02", "202601", 20260102, None):
        with pytest.raises(StoreError, match="发布日期") as exc:
            store.save_project_id(lib, "项目", "052", bad)
        assert exc.value.code == "invalid_data"


def test_blank_project_id_can_save_release_date_without_auto_assignment(lib):
    import bwpdiy.store as store

    create_project(lib, "项目")
    assert store.save_project_id(lib, "项目", "", "20260102") == ""
    assert store.load_project(lib, "项目") == {"id": "", "release_date": "20260102"}
    with pytest.raises(StoreError, match="三位"):
        store.save_project_id(lib, "项目", "52", "20260102")
    save_card(lib, "项目", "甲", {**SHIKIGAMI, "name": "甲"})
    assert store.load_project(lib, "项目") == {"id": "051", "release_date": "20260102"}


def test_release_date_only_defaults_new_main_shikigami(lib):
    create_project(lib, "项目", "051", "20260102")
    save_card(lib, "项目", "甲", {**SHIKIGAMI, "name": "甲"})
    assert load_card(lib, "项目", "甲")["version_date"] == "20260102"
    save_card(lib, "项目", "斩", {**FIGHT, "shikigami": "甲"})
    assert load_card(lib, "项目", "斩")["version_date"] == TODAY
    save_card(lib, "项目", "甲", {**SHIKIGAMI, "name": "甲", "id": "105101"})
    assert load_card(lib, "项目", "甲")["version_date"] == TODAY  # 已有式神不回溯发布日期

    create_project(lib, "无日期")
    save_card(lib, "无日期", "乙", {**SHIKIGAMI, "name": "乙"})
    assert load_card(lib, "无日期", "乙")["version_date"] == TODAY


def test_token_schema_is_explicit_and_type_scoped():
    assert validate_card({**FIGHT, "token": True}) == []
    assert any("白名单" in e for e in validate_card({**SHIKIGAMI, "token": True}))
    assert any("白名单" in e and "token" in e for e in validate_card({**ASSIST, "token": True}))
    assert any("token" in e for e in validate_card({**FIGHT, "token": 1}))


def test_text_layout_schema_and_store_round_trip(lib):
    """缺少枚举校验会接受拼写错误；保存过滤字段则会丢失用户排版选择。"""
    for mode in ("smart", "wrap", "off"):
        assert validate_card({**FIGHT, "text_layout": mode}) == []
    for bad in ("auto", False, 1, None):
        assert any("text_layout" in e for e in validate_card({**FIGHT, "text_layout": bad}))
    for size in (1, 24, 128):
        assert validate_card({**FIGHT, "text_layout": "off", "text_font_size": size}) == []
    for bad in (0, 129, 1.5, True, "24"):
        assert any("text_font_size" in e for e in validate_card(
            {**FIGHT, "text_font_size": bad}))
    mechanism = {"name": "测试", "frame": "skill", "text": "正文", "text_layout": "smart"}
    assert any("白名单" in e and "text_layout" in e for e in validate_mechanism(mechanism))
    create_project(lib, "项目")
    save_card(lib, "项目", "山风", SHIKIGAMI)
    save_card(lib, "项目", "斩", {**FIGHT, "text_layout": "off", "text_font_size": 18})
    saved = load_card(lib, "项目", "斩")
    assert saved["text_layout"] == "off"
    assert saved["text_font_size"] == 18


def test_ensure_card_id_public_and_in_place(lib):
    import bwpdiy.store as store

    store.create_project(lib, "项目")
    data = {**SHIKIGAMI, "name": "甲"}
    assert store.ensure_card_id(lib, "项目", data) == "105101"
    assert data["id"] == "105101"


def test_auto_id_ranges_and_gap_reuse(lib):
    create_project(lib, "项目")
    save_card(lib, "项目", "甲", {**SHIKIGAMI, "name": "甲"})
    save_card(lib, "项目", "乙", {**SHIKIGAMI, "name": "乙"})
    assert load_card(lib, "项目", "甲")["id"] == "105101"
    assert load_card(lib, "项目", "乙")["id"] == "105102"
    save_card(lib, "项目", "斩", {**FIGHT, "shikigami": "甲"})
    save_card(lib, "项目", "衍生", {**FIGHT, "name": "衍生", "shikigami": "甲", "token": True})
    summon = {**SHIKIGAMI, "name": "召唤", "shikigami": "甲"}
    save_card(lib, "项目", "召唤", summon)
    assert load_card(lib, "项目", "斩")["id"] == "10510101"
    assert load_card(lib, "项目", "衍生")["id"] == "10510151"
    assert load_card(lib, "项目", "召唤")["id"] == "10510199"

    save_card(lib, "项目", "丙", {**SHIKIGAMI, "name": "丙"})
    assert load_card(lib, "项目", "丙")["id"] == "105103"
    delete_card(lib, "项目", "乙")
    save_card(lib, "项目", "丁", {**SHIKIGAMI, "name": "丁"})
    assert load_card(lib, "项目", "丁")["id"] == "105102"


def test_auto_id_neutral_and_shared_derivative_range(lib):
    create_project(lib, "项目", "051")
    save_card(lib, "项目", "中立", {**FIGHT, "name": "中立", "shikigami": ""})
    assert load_card(lib, "项目", "中立")["id"] == "19999999"
    save_card(lib, "项目", "甲", {**SHIKIGAMI, "name": "甲"})
    save_card(lib, "项目", "衍生一", {**FIGHT, "name": "衍生一", "shikigami": "甲", "token": True})
    save_card(lib, "项目", "召唤一", {**SHIKIGAMI, "name": "召唤一", "shikigami": "甲"})
    save_card(lib, "项目", "衍生二", {**FIGHT, "name": "衍生二", "shikigami": "甲", "token": True})
    save_card(lib, "项目", "召唤二", {**SHIKIGAMI, "name": "召唤二", "shikigami": "甲"})
    assert load_card(lib, "项目", "衍生一")["id"] == "10510151"
    assert load_card(lib, "项目", "召唤一")["id"] == "10510199"
    assert load_card(lib, "项目", "衍生二")["id"] == "10510152"
    assert load_card(lib, "项目", "召唤二")["id"] == "10510198"


def test_auto_id_assist_uses_smaller_shikigami_prefix(lib):
    create_project(lib, "项目", "051")
    save_card(lib, "项目", "薰", {**SHIKIGAMI, "name": "薰"})
    save_card(lib, "项目", "山风", SHIKIGAMI)
    assert load_card(lib, "项目", "薰")["id"] == "105101"
    assert load_card(lib, "项目", "山风")["id"] == "105102"
    save_card(lib, "项目", "鸮羽共鸣", ASSIST)
    assert load_card(lib, "项目", "鸮羽共鸣")["id"] == "10510121"


def test_auto_id_assist_compares_prefixes_numerically(lib):
    create_project(lib, "项目", "051")
    save_card(lib, "项目", "甲", {**SHIKIGAMI, "name": "甲"})
    save_card(lib, "项目", "乙", {**SHIKIGAMI, "name": "乙", "id": "100000"})
    save_card(lib, "项目", "协战", {
        **ASSIST, "name": "协战", "shikigami1": "乙", "shikigami2": "甲"})
    assert load_card(lib, "项目", "协战")["id"] == "10000021"


def test_auto_id_assigns_missing_shikigami_dependency(lib):
    from bwpdiy.store import projects

    create_project(lib, "项目")
    shiki_dir = lib / "项目" / "shikigami"
    shiki_dir.mkdir()
    (shiki_dir / "甲.yaml").write_text(
        yaml.safe_dump({**SHIKIGAMI, "name": "甲"}, allow_unicode=True), encoding="utf-8")
    save_card(lib, "项目", "斩", {**FIGHT, "shikigami": "甲"})
    assert projects.load_project(lib, "项目") == {"id": "051", "release_date": ""}
    assert load_card(lib, "项目", "甲")["id"] == "105101"
    assert load_card(lib, "项目", "斩")["id"] == "10510101"


def test_auto_id_rejects_missing_or_invalid_shikigami(lib):
    create_project(lib, "项目", "051")
    with pytest.raises(StoreError, match="所属式神") as exc:
        save_card(lib, "项目", "斩", FIGHT)
    assert exc.value.code == "invalid_data"
    assert not (lib / "项目" / "cards" / "斩.yaml").exists()
    save_card(lib, "项目", "山风", {**SHIKIGAMI, "id": "手动"})
    with pytest.raises(StoreError, match="六位") as exc:
        save_card(lib, "项目", "斩", FIGHT)
    assert exc.value.code == "invalid_data"
    save_card(lib, "项目", "薰", {**SHIKIGAMI, "name": "薰", "id": "12345"})
    with pytest.raises(StoreError, match="六位") as exc:
        save_card(lib, "项目", "烈", {**SPELL, "shikigami": "薰"})
    assert exc.value.code == "invalid_data"


def test_auto_id_scans_all_projects_and_ignores_broken_yaml(lib):
    create_project(lib, "甲", "051")
    create_project(lib, "乙", "052")
    neutral = {**FIGHT, "name": "中立", "shikigami": ""}
    save_card(lib, "甲", "中立", neutral)
    (lib / "乙" / "cards" / "坏.yaml").write_text("a: [未闭合", encoding="utf-8")
    save_card(lib, "乙", "中立", neutral)
    assert load_card(lib, "甲", "中立")["id"] == "19999999"
    assert load_card(lib, "乙", "中立")["id"] == "19999998"


def test_auto_id_synchronizes_legacy_blank_id_versions(lib):
    create_project(lib, "项目", "051")
    shiki_dir = lib / "项目" / "shikigami"
    shiki_dir.mkdir()
    for version_date in ("20260101", "20260201"):
        data = {**SHIKIGAMI, "name": "甲", "id": "", "version_date": version_date}
        (shiki_dir / f"甲@{version_date}.yaml").write_text(
            yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    data = load_card(lib, "项目", "甲@20260201")
    save_card(lib, "项目", "甲@20260201", data)
    assert load_card(lib, "项目", "甲@20260101")["id"] == "105101"
    assert load_card(lib, "项目", "甲@20260201")["id"] == "105101"
    listed = list_cards(lib, "项目")["shikigami"]
    assert len(listed) == 1 and listed[0]["count"] == 2 and listed[0]["id"] == "105101"


def test_manual_id_synchronizes_legacy_blank_id_versions(lib):
    create_project(lib, "项目", "051")
    shiki_dir = lib / "项目" / "shikigami"
    shiki_dir.mkdir()
    for version_date in ("20260101", "20260201"):
        data = {**SHIKIGAMI, "name": "甲", "id": "", "version_date": version_date}
        (shiki_dir / f"甲@{version_date}.yaml").write_text(
            yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    data = {**load_card(lib, "项目", "甲@20260201"), "id": "123456"}
    save_card(lib, "项目", "甲@20260201", data)
    assert load_card(lib, "项目", "甲@20260101")["id"] == "123456"
    assert load_card(lib, "项目", "甲@20260201")["id"] == "123456"
    listed = list_cards(lib, "项目")["shikigami"]
    assert len(listed) == 1 and listed[0]["count"] == 2 and listed[0]["id"] == "123456"


def test_project_id_reuses_gap_for_auto_numbering(lib):
    import bwpdiy.store as store

    for project, project_id in (("甲", "051"), ("乙", "052"), ("丙", "053")):
        create_project(lib, project, project_id)
    create_project(lib, "丁")
    delete_project(lib, "乙")
    save_card(lib, "丁", "式神", {**SHIKIGAMI, "name": "式神"})
    assert store.load_project(lib, "丁") == {"id": "052", "release_date": ""}
    assert load_card(lib, "丁", "式神")["id"] == "105201"


def restrict_auto_id_candidates_to_first(monkeypatch):
    from bwpdiy.store import projects

    original = projects._first_available_id

    def only_first(candidates, used_ids):
        return original((next(iter(candidates)),), used_ids)

    monkeypatch.setattr(projects, "_first_available_id", only_first)


def test_auto_id_regular_range_exhaustion(lib, monkeypatch):
    create_project(lib, "项目", "051")
    save_card(lib, "项目", "山风", SHIKIGAMI)
    restrict_auto_id_candidates_to_first(monkeypatch)
    save_card(lib, "项目", "斩", FIGHT)
    with pytest.raises(StoreError, match="号段已耗尽") as exc:
        save_card(lib, "项目", "斩二", {**FIGHT, "name": "斩二"})
    assert exc.value.code == "forbidden"
    assert not (lib / "项目" / "cards" / "斩二.yaml").exists()


def test_auto_id_assist_range_exhaustion(lib, monkeypatch):
    create_project(lib, "项目", "051")
    save_card(lib, "项目", "山风", SHIKIGAMI)
    save_card(lib, "项目", "薰", {**SHIKIGAMI, "name": "薰"})
    restrict_auto_id_candidates_to_first(monkeypatch)
    save_card(lib, "项目", "协战一", {**ASSIST, "name": "协战一"})
    with pytest.raises(StoreError, match="号段已耗尽") as exc:
        save_card(lib, "项目", "协战二", {**ASSIST, "name": "协战二"})
    assert exc.value.code == "forbidden"
    assert not (lib / "项目" / "cards" / "协战二.yaml").exists()


def test_auto_id_derivative_range_exhaustion(lib, monkeypatch):
    create_project(lib, "项目", "051")
    save_card(lib, "项目", "山风", SHIKIGAMI)
    restrict_auto_id_candidates_to_first(monkeypatch)
    save_card(lib, "项目", "衍生一", {**FIGHT, "name": "衍生一", "token": True})
    with pytest.raises(StoreError, match="号段已耗尽") as exc:
        save_card(lib, "项目", "衍生二", {**FIGHT, "name": "衍生二", "token": True})
    assert exc.value.code == "forbidden"
    assert not (lib / "项目" / "cards" / "衍生二.yaml").exists()


def test_auto_id_neutral_range_exhaustion(lib, monkeypatch):
    create_project(lib, "项目", "051")
    restrict_auto_id_candidates_to_first(monkeypatch)
    save_card(lib, "项目", "中立一", {**FIGHT, "name": "中立一", "shikigami": ""})
    with pytest.raises(StoreError, match="号段已耗尽") as exc:
        save_card(lib, "项目", "中立二", {**FIGHT, "name": "中立二", "shikigami": ""})
    assert exc.value.code == "forbidden"
    assert not (lib / "项目" / "cards" / "中立二.yaml").exists()


def test_dependency_assignment_rolls_back_after_outer_directory_conflict(lib):
    import bwpdiy.store as store

    create_project(lib, "项目")
    for stem, version_date in (("甲", "20260101"), ("甲@20260201", "20260201")):
        write_card_yaml(lib, "项目", stem,
                        {**SHIKIGAMI, "name": "甲", "id": "", "version_date": version_date},
                        sub="shikigami")
    with pytest.raises(StoreError, match="与卡牌类型不符") as exc:
        save_card(lib, "项目", "甲", {**FIGHT, "shikigami": "甲"})
    assert exc.value.code == "already_exists"
    assert store.load_project(lib, "项目") == {"id": "", "release_date": ""}
    assert load_card(lib, "项目", "甲")["id"] == ""
    assert load_card(lib, "项目", "甲@20260201")["id"] == ""
    assert not (lib / "项目" / "cards" / "甲.yaml").exists()


def test_dependency_assignment_rolls_back_after_outer_write_failure(lib, monkeypatch):
    import bwpdiy.store as store
    from bwpdiy.store import projects

    create_project(lib, "项目")
    for stem, version_date in (("甲", "20260101"), ("甲@20260201", "20260201")):
        write_card_yaml(lib, "项目", stem,
                        {**SHIKIGAMI, "name": "甲", "id": "", "version_date": version_date},
                        sub="shikigami")
    original = projects._dump_yaml

    def fail_main(path, data):
        if path.name == "斩.yaml":
            raise OSError("模拟外层主文件写盘失败")
        return original(path, data)

    monkeypatch.setattr(projects, "_dump_yaml", fail_main)
    with pytest.raises(OSError, match="外层主文件"):
        save_card(lib, "项目", "斩", {**FIGHT, "shikigami": "甲"})
    assert store.load_project(lib, "项目") == {"id": "", "release_date": ""}
    assert load_card(lib, "项目", "甲")["id"] == ""
    assert load_card(lib, "项目", "甲@20260201")["id"] == ""
    assert not (lib / "项目" / "cards" / "斩.yaml").exists()


def test_legacy_group_sibling_write_failure_rolls_back_every_version(lib, monkeypatch):
    from bwpdiy.store import projects

    create_project(lib, "项目", "051")
    for stem, version_date in (("甲@20260101", "20260101"), ("甲@20260201", "20260201")):
        write_card_yaml(lib, "项目", stem,
                        {**SHIKIGAMI, "name": "甲", "id": "", "version_date": version_date},
                        sub="shikigami")
    original = projects._dump_yaml

    def fail_sibling(path, data):
        if path.name == "甲@20260101.yaml" and data.get("id") == "105101":
            raise OSError("模拟历史版本写盘失败")
        return original(path, data)

    monkeypatch.setattr(projects, "_dump_yaml", fail_sibling)
    with pytest.raises(OSError, match="历史版本"):
        save_card(lib, "项目", "甲@20260201", load_card(lib, "项目", "甲@20260201"))
    assert load_card(lib, "项目", "甲@20260101")["id"] == ""
    assert load_card(lib, "项目", "甲@20260201")["id"] == ""
    listed = list_cards(lib, "项目")["shikigami"]
    assert len(listed) == 1 and listed[0]["count"] == 2 and listed[0]["id"] is None


def test_legacy_blank_id_rename_keeps_versions_and_references_together(lib):
    create_project(lib, "项目", "051")
    for stem, version_date in (("甲", "20260101"), ("甲@20260201", "20260201")):
        write_card_yaml(lib, "项目", stem,
                        {**SHIKIGAMI, "name": "甲", "id": "", "version_date": version_date},
                        sub="shikigami")
    save_card(lib, "项目", "斩", {**FIGHT, "id": "12345678", "shikigami": "甲"})
    data = {**load_card(lib, "项目", "甲"), "name": "乙"}
    path, _ = save_card(lib, "项目", "甲", data)
    assert path.name == "乙.yaml"
    assert load_card(lib, "项目", "甲@20260201")["name"] == "乙"
    assert load_card(lib, "项目", "甲@20260201")["id"] == "105101"
    assert load_card(lib, "项目", "斩")["shikigami"] == "乙"
    listed = list_cards(lib, "项目")["shikigami"]
    assert len(listed) == 1 and listed[0]["count"] == 2
    assert listed[0]["name"] == "乙" and listed[0]["id"] == "105101"


def test_legacy_blank_id_preserves_implicit_artwork_and_cleanup(lib):
    create_project(lib, "项目", "051")
    card = {**FIGHT, "name": "旧卡", "id": "", "shikigami": ""}
    write_card_yaml(lib, "项目", "旧卡", card)
    image = lib / "项目" / "images" / "旧卡.png"
    image.write_bytes(b"old")
    save_card(lib, "项目", "旧卡", card)
    saved = load_card(lib, "项目", "旧卡")
    assert saved["id"] == "19999999"
    assert saved["artwork"]["images"][0]["path"] == "旧卡.png"
    assert cleanup_unused_images(lib) == []
    assert image.read_bytes() == b"old"


def test_legacy_blank_id_rename_preserves_implicit_artwork_and_transform(lib):
    create_project(lib, "项目", "051")
    card = {**FIGHT, "name": "旧名", "id": "", "shikigami": "",
            "artwork": {"images": [{"offset_x": 7, "scale": 1.2}]}}
    write_card_yaml(lib, "项目", "旧名", card)
    image = lib / "项目" / "images" / "旧名.png"
    image.write_bytes(b"old")
    path, _ = save_card(lib, "项目", "旧名", {**card, "name": "新名"})
    assert path.name == "新名.yaml"
    first = load_card(lib, "项目", "新名")["artwork"]["images"][0]
    assert first == {"offset_x": 7, "scale": 1.2, "path": "旧名.png"}
    assert cleanup_unused_images(lib) == []
    assert image.read_bytes() == b"old"


def test_legacy_blank_id_versions_preserve_implicit_artwork(lib):
    create_project(lib, "项目", "051")
    for stem, version_date in (("旧卡", "20260101"), ("旧卡@20260201", "20260201")):
        write_card_yaml(lib, "项目", stem,
                        {**FIGHT, "name": "旧卡", "id": "", "shikigami": "",
                         "version_date": version_date})
    image = lib / "项目" / "images" / "旧卡.png"
    image.write_bytes(b"old")
    save_card(lib, "项目", "旧卡@20260201", load_card(lib, "项目", "旧卡@20260201"))
    for stem in ("旧卡", "旧卡@20260201"):
        saved = load_card(lib, "项目", stem)
        assert saved["id"] == "19999999"
        assert saved["artwork"]["images"][0]["path"] == "旧卡.png"
    assert cleanup_unused_images(lib) == []
    assert image.read_bytes() == b"old"


def test_create_and_list_projects(lib):
    create_project(lib, "山风")
    create_project(lib, "鸩")
    assert list_projects(lib) == ["山风", "鸩"]
    # 出厂骨架：空项目（cards/ + images/，无默认式神卡）
    assert (lib / "山风" / "cards").is_dir()
    assert (lib / "山风" / "images").is_dir()
    assert not (lib / "山风" / "shikigami.yaml").exists()
    assert list_cards(lib, "山风") == {"shikigami": [], "cards": []}


def test_list_projects_empty(lib):
    assert list_projects(lib) == []


def test_create_project_duplicate(lib):
    create_project(lib, "山风")
    with pytest.raises(StoreError, match="已存在"):
        create_project(lib, "山风")


def test_rename_project(lib):
    create_project(lib, "山风")
    card = {**FIGHT, "shikigami": ""}
    save_card(lib, "山风", "斩", card)
    rename_project(lib, "山风", "岚")
    assert list_projects(lib) == ["岚"]
    assert load_card(lib, "岚", "斩") == {**with_today(card), "id": "19999999"}


def test_rename_project_errors(lib):
    create_project(lib, "山风")
    create_project(lib, "鸩")
    with pytest.raises(StoreError, match="不存在"):
        rename_project(lib, "无", "有")
    with pytest.raises(StoreError, match="已存在"):
        rename_project(lib, "山风", "鸩")


def test_delete_project(lib):
    create_project(lib, "山风")
    delete_project(lib, "山风")
    assert list_projects(lib) == []
    with pytest.raises(StoreError, match="不存在"):
        delete_project(lib, "山风")


# ---------- 名称安全 / 路径注入 ----------

@pytest.mark.parametrize("bad", [
    "", "  ", ".", "..", "../evil", "a/b", "a\\b", "a:b", "a*b", "a?b",
    'a"b', "a<b", "a>b", "a|b", "a..b/..", "尾点.", " 首尾空白", "首尾空白 ",
])
def test_project_name_injection_rejected(lib, bad):
    with pytest.raises(StoreError, match="项目名"):
        create_project(lib, bad)


@pytest.mark.parametrize("bad", [
    "CON", "con", "PRN", "AUX", "NUL", "nul",
    "COM1", "com9", "LPT1", "lpt9", "con.txt",
])
def test_reserved_device_names_rejected(lib, bad):
    with pytest.raises(StoreError, match="保留"):
        create_project(lib, bad)


def test_rename_to_reserved_name(lib):
    create_project(lib, "山风")
    with pytest.raises(StoreError) as exc:
        rename_project(lib, "山风", "NUL")
    assert "保留" in str(exc.value)
    assert "已存在" not in str(exc.value)  # Windows 上 NUL.exists() 为真，不得误报


@pytest.mark.parametrize("reserved", ["mechanisms", "Mechanisms", "MECHANISMS"])
def test_mechanisms_project_name_rejected_everywhere(lib, reserved):
    """共享机制目录保留名不区分大小写，且删除等路径操作也不能绕过。"""
    create_project(lib, "山风")
    shared = lib / "mechanisms"
    shared.mkdir()
    keep = shared / "keep.yaml"
    keep.write_text("name: 保留机制", encoding="utf-8")
    with pytest.raises(StoreError, match="机制共享池保留目录名"):
        create_project(lib, reserved)
    with pytest.raises(StoreError, match="机制共享池保留目录名"):
        rename_project(lib, "山风", reserved)
    with pytest.raises(StoreError, match="机制共享池保留目录名"):
        delete_project(lib, reserved)
    assert keep.is_file() and list_projects(lib) == ["山风"]


def test_card_name_reserved_rejected(lib):
    create_project(lib, "山风")
    with pytest.raises(StoreError, match="保留"):
        save_card(lib, "山风", "NUL", FIGHT)


@pytest.mark.parametrize("bad", ["", "..", "../x", "a/b", "a\\b", "a?b"])
def test_card_name_injection_rejected(lib, bad):
    create_project(lib, "山风")
    with pytest.raises(StoreError, match="卡名"):
        save_card(lib, "山风", bad, FIGHT)


def test_project_dir_not_escape(lib):
    create_project(lib, "山风")
    # 注入名即使已存在文件也不得命中
    (lib.parent / "evil.yaml").write_text("{}", encoding="utf-8")
    with pytest.raises(StoreError):
        load_card(lib, "山风", "../evil")


# ---------- 卡牌 CRUD ----------

def test_card_round_trip(lib):
    create_project(lib, "山风")
    card = {**FIGHT, "shikigami": ""}
    save_card(lib, "山风", "斩", card)
    assert list_cards(lib, "山风") == {
        "shikigami": [], "cards": [entry("斩", "斩", cid="19999999", shiki="")]}
    assert load_card(lib, "山风", "斩") == {**with_today(card), "id": "19999999"}


def test_list_cards_reads_name_and_sorts(lib):
    """列表 name 取自文件内容；各组按 name 排序，损坏/非映射文件 name=None 仍列出且排最后。"""
    create_project(lib, "山风")
    save_card(lib, "山风", "100307", SHIKIGAMI)        # name=山风
    save_card(lib, "山风", "10030701", FIGHT)          # name=斩
    save_card(lib, "山风", "10030702", SPELL)          # name=烈
    (lib / "山风" / "cards" / "坏.yaml").write_text("- 这不是映射", encoding="utf-8")
    listed = list_cards(lib, "山风")
    assert listed["shikigami"] == [entry("100307", "山风", cid="105101", stats=True)]
    assert listed["cards"] == [
        entry("10030701", "斩", cid="10510101", shiki="山风"),
        entry("10030702", "烈", cid="10510102", shiki="山风", rarity="SR", ctype="法术"),
        entry("坏", None, vd=""),
    ]


def test_save_preserves_unicode_and_key_order(lib):
    create_project(lib, "山风")
    card = {**FIGHT, "shikigami": ""}
    save_card(lib, "山风", "斩", card)
    text = (lib / "山风" / "cards" / "斩.yaml").read_text(encoding="utf-8")
    assert "斩" in text and "\\u" not in text  # 中文不转义
    keys = [line.split(":")[0] for line in text.splitlines() if line and not line.startswith(" ")]
    assert keys == [*card.keys(), "id", "version_date"]  # 自动 id 与日期按保存顺序追加


def test_load_card_missing(lib):
    create_project(lib, "山风")
    with pytest.raises(StoreError, match="不存在"):
        load_card(lib, "山风", "无此卡")


@pytest.mark.parametrize("content", [
    "- 这不是映射",
    "a: [未闭合",
    b"\xff\xfe\x00invalid-utf8",
])
def test_load_card_rejects_invalid_yaml(lib, content):
    create_project(lib, "山风")
    path = lib / "山风" / "cards" / "坏.yaml"
    path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
    with pytest.raises(StoreError, match="yaml"):
        load_card(lib, "山风", "坏")


def test_load_card_empty_file(lib):
    create_project(lib, "山风")
    (lib / "山风" / "cards" / "空.yaml").write_text("", encoding="utf-8")
    assert load_card(lib, "山风", "空") == {}


def test_rename_project_invalid_new_name(lib):
    create_project(lib, "山风")
    with pytest.raises(StoreError, match="项目名"):
        rename_project(lib, "山风", "../evil")
    assert list_projects(lib) == ["山风"]  # 未发生移动


def test_stat_matrix_parity_with_render():
    """store 与 render 双份 stat 适用矩阵键集/signed 口径对账（防漂移）。"""
    from bwpdiy.render.badges import _STAT_MATRIX
    from bwpdiy.store import schema

    store_keys = {(t, f) for t, fields in schema._STATS_BY_TYPE.items() for f in fields}
    assert store_keys == set(_STAT_MATRIX.keys())
    for (_ctype, field), mode in _STAT_MATRIX.items():
        assert (field in schema._SIGNED_STATS) == (mode == "signed"), field


def test_store_error_codes(lib):
    """StoreError 携带语义 code，供 web 层分派状态码（不依赖消息关键词）。"""
    with pytest.raises(StoreError) as e:
        create_project(lib, "../evil")
    assert e.value.code == "invalid_name"
    create_project(lib, "山风")
    with pytest.raises(StoreError) as e:
        create_project(lib, "山风")
    assert e.value.code == "already_exists"
    with pytest.raises(StoreError) as e:
        delete_project(lib, "无此项目")
    assert e.value.code == "not_found"
    with pytest.raises(StoreError) as e:
        load_card(lib, "山风", "无此卡")
    assert e.value.code == "not_found"
    (lib / "山风" / "cards" / "坏.yaml").write_text("a: [未闭合", encoding="utf-8")
    with pytest.raises(StoreError) as e:
        load_card(lib, "山风", "坏")
    assert e.value.code == "invalid_data"


def test_delete_card(lib):
    create_project(lib, "山风")
    save_card(lib, "山风", "斩", {**FIGHT, "shikigami": ""})
    delete_card(lib, "山风", "斩")
    assert list_cards(lib, "山风")["cards"] == []
    with pytest.raises(StoreError, match="不存在"):
        delete_card(lib, "山风", "斩")


def test_shikigami_card_deletable(lib):
    """式神卡可删；引用它的卡保留失效字符串，不级联。"""
    create_project(lib, "山风")
    save_card(lib, "山风", "100307", SHIKIGAMI)
    save_card(lib, "山风", "斩", FIGHT)
    delete_card(lib, "山风", "100307")
    assert list_cards(lib, "山风")["shikigami"] == []
    assert load_card(lib, "山风", "斩")["shikigami"] == "山风"  # 失效引用保留
    with pytest.raises(StoreError, match="不存在"):
        delete_card(lib, "山风", "100307")


def test_save_card_type_dispatches_directory(lib):
    """保存目录由 data["type"] 决定：式神 → shikigami/，其余 → cards/；stem 任意。"""
    create_project(lib, "山风")
    path, updated = save_card(lib, "山风", "100307", SHIKIGAMI)
    assert path == lib / "山风" / "shikigami" / "100307.yaml"
    assert updated == []
    path, _ = save_card(lib, "山风", "10030701", FIGHT)
    assert path == lib / "山风" / "cards" / "10030701.yaml"
    # 同名文件已存在于另一目录（类型与目录不符）→ 报错指引
    with pytest.raises(StoreError, match="与卡牌类型不符"):
        save_card(lib, "山风", "100307", {**FIGHT, "shikigami": "山风"})
    assert load_card(lib, "山风", "100307") == {**with_today(SHIKIGAMI), "id": "105101"}  # 未被覆盖


def test_save_card_name_ne_stem(lib):
    """name==文件名强制校验已删除：文件名任意，卡名以文件内容为准。"""
    create_project(lib, "山风")
    save_card(lib, "山风", "10030701", {**FIGHT, "name": "突", "shikigami": ""})
    assert load_card(lib, "山风", "10030701")["name"] == "突"
    listed = list_cards(lib, "山风")["cards"]
    assert listed == [entry("10030701", "突", cid="19999999", shiki="")]


def test_save_card_validates_schema(lib):
    create_project(lib, "山风")
    with pytest.raises(SchemaError) as exc:
        save_card(lib, "山风", "斩", {"type": "战斗", "name": "斩", "power": 1})
    assert "power" in str(exc.value)
    # 校验失败不落盘
    assert not (lib / "山风" / "cards" / "斩.yaml").exists()


# ---------- 数量上限 / 式神名唯一 / 改名联动 ----------

def test_max_cards_limit(lib, monkeypatch):
    """非式神卡新增超 MAX_CARDS 拒绝（覆盖已有卡不计入）；式神卡不占额度。"""
    import bwpdiy.store.projects as projects

    monkeypatch.setattr(projects, "MAX_CARDS", 2)
    create_project(lib, "山风")
    save_card(lib, "山风", "100307", SHIKIGAMI)          # 式神卡不计入
    save_card(lib, "山风", "斩", FIGHT)
    save_card(lib, "山风", "烈", SPELL)
    save_card(lib, "山风", "斩", {**FIGHT, "power+": 2})  # 覆盖已有卡不计入
    with pytest.raises(StoreError, match="上限") as exc:
        save_card(lib, "山风", "突", FORM)
    assert exc.value.code == "forbidden"
    assert not (lib / "山风" / "cards" / "突.yaml").exists()


def test_max_shikigami_limit(lib, monkeypatch):
    """式神卡新增超 MAX_SHIKIGAMI 拒绝（覆盖已有卡不计入）。"""
    import bwpdiy.store.projects as projects

    monkeypatch.setattr(projects, "MAX_SHIKIGAMI", 2)
    create_project(lib, "山风")
    save_card(lib, "山风", "100307", SHIKIGAMI)
    save_card(lib, "山风", "100308", {**SHIKIGAMI, "name": "薰"})
    save_card(lib, "山风", "100307", {**SHIKIGAMI, "power": 4})  # 覆盖已有卡不计入
    with pytest.raises(StoreError, match="式神上限") as exc:
        save_card(lib, "山风", "100309", {**SHIKIGAMI, "name": "辉夜姬"})
    assert exc.value.code == "forbidden"
    assert not (lib / "山风" / "shikigami" / "100309.yaml").exists()


def test_shikigami_name_unique(lib):
    """式神卡 name 全项目唯一（引用按名关联）；同 id+卡名的多版本同名允许。"""
    create_project(lib, "山风")
    save_card(lib, "山风", "100307", SHIKIGAMI)
    with pytest.raises(SchemaError, match="唯一"):
        save_card(lib, "山风", "200307", {**SHIKIGAMI, "id": "200307"})  # 跨组同名拒绝
    # 同组（id+name 均相同）另一文件：视作多版本，允许
    save_card(lib, "山风", "100307@20260102", {**with_today(SHIKIGAMI), "id": "105101"})
    # 同名覆盖自身（同 stem）不冲突
    save_card(lib, "山风", "100307", {**SHIKIGAMI, "id": "105101", "power": 4})
    assert load_card(lib, "山风", "100307")["power"] == 4


def test_rename_shikigami_cascades(lib):
    """式神改名联动：其余卡的 shikigami/shikigami1/shikigami2 引用同步改写。"""
    create_project(lib, "山风")
    save_card(lib, "山风", "100307", SHIKIGAMI)
    save_card(lib, "山风", "100816", {**SHIKIGAMI, "name": "薰"})
    save_card(lib, "山风", "斩", FIGHT)                              # shikigami: 山风
    save_card(lib, "山风", "鸮羽共鸣", ASSIST)                       # shikigami1: 山风
    save_card(lib, "山风", "烈", SPELL)                              # shikigami: 山风
    renamed = {**SHIKIGAMI, "name": "岚"}
    _, updated = save_card(lib, "山风", "100307", renamed)
    assert sorted(updated) == ["斩", "烈", "鸮羽共鸣"]
    assert load_card(lib, "山风", "斩")["shikigami"] == "岚"
    assert load_card(lib, "山风", "烈")["shikigami"] == "岚"
    assist = load_card(lib, "山风", "鸮羽共鸣")
    assert assist["shikigami1"] == "岚" and assist["shikigami2"] == "薰"  # 只改命中的引用
    # 未改名再保存：无联动
    _, updated = save_card(lib, "山风", "100307", renamed)
    assert updated == []


def test_rename_cascade_only_for_shikigami(lib):
    """非式神卡保存（即使改了自身 name）不触发引用联动。"""
    create_project(lib, "山风")
    save_card(lib, "山风", "100307", SHIKIGAMI)
    save_card(lib, "山风", "斩", FIGHT)
    _, updated = save_card(lib, "山风", "斩", {**FIGHT, "name": "斩改"})
    assert updated == []
    assert load_card(lib, "山风", "100307") == {**with_today(SHIKIGAMI), "id": "105101"}


def test_rename_card_renames_file_without_id(lib):
    """旧文件无 id 且按卡名命名：自动补 id 后改名仍同步重命名 yaml。"""
    create_project(lib, "山风")
    card = {**FIGHT, "shikigami": ""}
    (lib / "山风" / "cards" / "斩.yaml").write_text(
        yaml.safe_dump(card, allow_unicode=True), encoding="utf-8")
    path, _ = save_card(lib, "山风", "斩", {**card, "name": "斩改"})
    assert path.name == "斩改.yaml"
    assert not (lib / "山风" / "cards" / "斩.yaml").exists()
    assert load_card(lib, "山风", "斩改")["name"] == "斩改"


def test_rename_card_with_id_keeps_stem(lib):
    """有 id 卡改名：文件名与卡名脱钩保持不动（BWPro 按 id 取文件）。"""
    create_project(lib, "山风")
    save_card(lib, "山风", "100301", {**FIGHT, "id": "100301"})
    path, _ = save_card(lib, "山风", "100301", {**FIGHT, "id": "100301", "name": "斩改"})
    assert path.name == "100301.yaml"
    assert load_card(lib, "山风", "100301")["name"] == "斩改"


def test_rename_card_custom_stem_kept(lib):
    """旧文件无 id 但文件名本就和卡名脱钩：改名不重命名。"""
    create_project(lib, "山风")
    card = {**FIGHT, "shikigami": ""}
    (lib / "山风" / "cards" / "100301.yaml").write_text(
        yaml.safe_dump(card, allow_unicode=True), encoding="utf-8")
    path, _ = save_card(lib, "山风", "100301", {**card, "name": "斩改"})
    assert path.name == "100301.yaml"


def test_rename_card_file_conflict(lib):
    """无 id 改名的目标文件名已存在：报 SchemaError，原文件不动。"""
    create_project(lib, "山风")
    card = {**FIGHT, "shikigami": ""}
    for stem, data in (("斩", card), ("突", {**card, "name": "突"})):
        (lib / "山风" / "cards" / f"{stem}.yaml").write_text(
            yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    with pytest.raises(SchemaError, match="已存在"):
        save_card(lib, "山风", "斩", {**card, "name": "突"})
    assert load_card(lib, "山风", "斩")["name"] == "斩"


def test_rename_card_illegal_name(lib):
    """无 id 改名但新卡名不是合法文件名：报 SchemaError 并指引填写 id，不落盘。"""
    create_project(lib, "山风")
    card = {**FIGHT, "shikigami": ""}
    (lib / "山风" / "cards" / "斩.yaml").write_text(
        yaml.safe_dump(card, allow_unicode=True), encoding="utf-8")
    with pytest.raises(SchemaError, match="id"):
        save_card(lib, "山风", "斩", {**card, "name": "斩:改"})
    assert load_card(lib, "山风", "斩")["name"] == "斩"  # 原文件内容不变


def test_rename_conflict_keeps_references_intact(lib):
    """式神改名但重命名目标冲突：报错时引用联动不得先行落盘（悬空引用回归）。"""
    create_project(lib, "山风")
    (lib / "山风" / "shikigami").mkdir()
    (lib / "山风" / "shikigami" / "山风.yaml").write_text(
        yaml.safe_dump(SHIKIGAMI, allow_unicode=True), encoding="utf-8")
    save_card(lib, "山风", "岚", {**SHIKIGAMI, "name": "薰"})      # 占用目标文件名（卡名不同）
    save_card(lib, "山风", "斩", {**FIGHT, "id": "12345678"})     # 手动 id，不触发依赖补号
    with pytest.raises(SchemaError, match="已存在"):
        save_card(lib, "山风", "山风", {**SHIKIGAMI, "name": "岚"})
    assert load_card(lib, "山风", "斩")["shikigami"] == "山风"      # 引用未被先行改写
    assert load_card(lib, "山风", "山风")["name"] == "山风"         # 原卡未落盘
    # 换一个不冲突的名字重试：联动正常生效
    _, updated = save_card(lib, "山风", "山风", {**SHIKIGAMI, "name": "山风改"})
    assert updated == ["斩"]
    assert load_card(lib, "山风", "斩")["shikigami"] == "山风改"


def test_rename_card_case_only(lib):
    """纯大小写改名（Windows 大小写不敏感）不误判自身为冲突。"""
    create_project(lib, "山风")
    card = {**FIGHT, "name": "zhan", "shikigami": ""}
    (lib / "山风" / "cards" / "zhan.yaml").write_text(
        yaml.safe_dump(card, allow_unicode=True), encoding="utf-8")
    path, _ = save_card(lib, "山风", "zhan", {**card, "name": "Zhan"})
    assert load_card(lib, "山风", path.stem)["name"] == "Zhan"


# ---------- schema 校验：正例 ----------

@pytest.mark.parametrize("card", [
    SHIKIGAMI,
    FIGHT,
    SPELL,
    {**SPELL, "evolve": True, "power+": 1, "health+": -1},
    {**FIGHT, "evolve": True},                          # 战斗可觉醒
    {**FORM, "evolve": True},                           # 形态可觉醒
    {**FIELD, "evolve": True},                          # 幻境可觉醒
    {**SPELL, "special_type": "衍生"},
    {**FIGHT, "frame_variant": "norm"},                 # 框品：战斗可携带
    {**SPELL, "frame_variant": "blue"},                 # 琉璃
    {**FORM, "frame_variant": "black"},                 # 墨染
    {**FIELD, "frame_variant": "red"},                  # 百炼
    {**SHIKIGAMI, "frame_variant": "black"},            # 式神可携带（牌框同形态）
    {**ASSIST, "frame_variant": "blue"},                # 协战可携带
    {**SHIKIGAMI, "level": 2},                          # 标记扩展：式神可选等级
    {**SHIKIGAMI, "faction_style": 1},                  # 标记扩展：派系样式 1-3
    {**SHIKIGAMI, "level_color": "cyan"},               # 勾玉颜色（凡可带 level 者皆可）
    {**FIGHT, "level_color": "brown"},
    {**SHIKIGAMI, "level_color": "greyblue"},
    {**SHIKIGAMI, "level_color": "orange"},
    {**ASSIST, "level_color": "purple"},
    {**ASSIST, "duo_frame": True},                      # 协战双式神框开关（可选布尔）
    {**SHIKIGAMI, "portrait": {}},                      # 头像变换段：全键可缺省
    {**SHIKIGAMI, "portrait": {"offset_x": 4, "offset_y": -2, "scale": 1.2, "rotate": 15}},
    {**SHIKIGAMI, "portrait": {"frame": False}},        # 头像框开关（可选布尔）
    {**SHIKIGAMI, "power_color": "red"},                # 数值变色（红=debuff/受伤）
    {**FIGHT, "shield+_color": "green"},                # 绿=buff
    {**FIELD, "durability_color": "purple"},            # 紫=中毒
    FORM,
    FIELD,
    ASSIST,
    {**FIGHT, "artwork": {"images": [
        {"path": "a.png"},
        {"path": "b.png", "offset_x": 0, "offset_y": -12, "scale": 1.15, "rotate": 30},
        {},
    ]}},
    {"type": "法术", "name": "最简", "rarity": "N"},
    {"type": "法术", "name": "带 id", "id": "100301", "rarity": "N"},
    {"type": "法术", "name": "衍生"},                  # rarity/level 均可缺省（衍生牌口径）
    {"type": "战斗", "name": "衍生斩", "power+": -1},   # 缺稀有度+带符号数值
    {**FIGHT, "layout": {"elements": {"name": {"pos": [1, 2]}},
                         "text_regions": {"desc": {"width": 300}}}},  # 单卡布局覆盖段
])
def test_validate_ok(card):
    assert validate_card(card) == []


# ---------- schema 校验：反例（消息含字段名） ----------

@pytest.mark.parametrize("card, needle", [
    ({"name": "x"}, "type"),
    ({**FIGHT, "type": "装备"}, "type"),
    ({**FIGHT, "name": ""}, "name"),
    ({**FIGHT, "id": 100301}, "id"),
    ({**SHIKIGAMI, "faction": "黄金"}, "faction"),
    ({**FIGHT, "rarity": "UR"}, "rarity"),
    ({**FIGHT, "level": 4}, "level"),
    ({**FIGHT, "level": "1"}, "level"),
    ({**FIGHT, "evolve": "是"}, "evolve"),
    ({**ASSIST, "evolve": True}, "evolve"),             # 协战不可觉醒（白名单之外）
    ({**ASSIST, "shikigami": "山风"}, "shikigami"),     # 协战用 shikigami1/shikigami2，不收 shikigami
    ({**FIGHT, "shikigami1": "山风"}, "shikigami1"),    # 双式神引用为协战专属
    ({**ASSIST, "shikigami1": 1}, "shikigami1"),        # 引用必须是字符串
    ({**SHIKIGAMI, "evolve": True}, "evolve"),          # 式神不可觉醒
    ({**FIGHT, "frame_variant": "gold"}, "frame_variant"),   # 非法框品
    ({**FIGHT, "frame_variant": 1}, "frame_variant"),
    ({**ASSIST, "frame_variant": "gold"}, "frame_variant"),     # 协战同样校验框品枚举
    ({**ASSIST, "duo_frame": "是"}, "duo_frame"),       # 必须布尔
    ({**FIGHT, "duo_frame": True}, "duo_frame"),        # 双式神框为协战专属（白名单之外）
    ({**FIGHT, "portrait": {}}, "portrait"),            # 头像变换段为式神专属（白名单之外）
    ({**SHIKIGAMI, "portrait": []}, "portrait"),        # 必须是映射
    ({**SHIKIGAMI, "portrait": {"scale": 0}}, "portrait"),        # scale 须正数
    ({**SHIKIGAMI, "portrait": {"offset_x": "1"}}, "portrait"),   # 数值键须数字
    ({**SHIKIGAMI, "portrait": {"zoom": 1}}, "portrait"),         # 未知键
    ({**SHIKIGAMI, "portrait": {"frame": "否"}}, "portrait"),     # frame 必须布尔
    ({**SHIKIGAMI, "power": True}, "power"),          # bool 不算 int
    ({**SHIKIGAMI, "health": -1}, "health"),          # 非负
    ({**FIGHT, "power+": "1"}, "power+"),
    # 表外组合（stat 适用矩阵）
    ({**FIGHT, "power": 1}, "power"),                 # 战斗无裸 power
    ({**SPELL, "power+": 1}, "power+"),               # 非觉醒法术无 stat
    ({**FORM, "durability": 3}, "durability"),
    ({**FIELD, "health": 3}, "health"),
    ({**ASSIST, "power+": 1}, "power+"),
    ({**SHIKIGAMI, "level": 4}, "level"),             # 式神等级同样限 1-3
    ({**SHIKIGAMI, "level": "1"}, "level"),
    ({**SHIKIGAMI, "faction_style": 4}, "faction_style"),
    ({**SHIKIGAMI, "faction_style": "2"}, "faction_style"),
    ({**FIGHT, "faction_style": 1}, "faction_style"),   # 派系样式为式神专属（白名单之外）
    ({**FIGHT, "level_color": "gold"}, "level_color"),  # 非法勾玉颜色
    ({**FIGHT, "power+_color": "blue"}, "power+_color"),  # 数值变色仅 red/green/purple
    ({**FIGHT, "health_color": "red"}, "health_color"),   # 变色伴随字段须在 stat 矩阵内
    ({**SHIKIGAMI, "rarity": "R"}, "rarity"),         # 式神无稀有度
    ({**FIGHT, "未知字段": 1}, "未知字段"),
    ({**FIGHT, "layout": "x"}, "layout"),                        # 布局覆盖段须为映射
    ({**FIGHT, "layout": {"junk": {}}}, "layout.junk"),          # 只允许 elements/text_regions
    ({**FIGHT, "layout": {"elements": {"name": "x"}}}, "layout.elements"),  # 项须为键值映射
    # artwork 结构形状
    ({**FIGHT, "artwork": []}, "artwork"),
    ({**FIGHT, "artwork": {"images": "a.png"}}, "images"),
    ({**FIGHT, "artwork": {"images": ["a.png"]}}, "images"),
    ({**FIGHT, "artwork": {"images": [{"path": 1}]}}, "path"),
    ({**FIGHT, "artwork": {"images": [{"offset_x": "左"}]}}, "offset_x"),
    ({**FIGHT, "artwork": {"images": [{"scale": 0}]}}, "scale"),
    ({**FIGHT, "artwork": {"images": [{"rotate": "九十"}]}}, "rotate"),
])
def test_validate_rejects(card, needle):
    errors = validate_card(card)
    assert errors, f"应判非法：{card}"
    assert any(needle in e for e in errors), errors


def test_validate_missing_required_shikigami():
    errors = validate_card({"type": "式神", "name": "x"})
    joined = "\n".join(errors)
    for field in ("faction", "power", "health"):
        assert field in joined


def test_validate_collects_multiple_errors():
    errors = validate_card({"type": "战斗", "name": "", "level": 9, "多余": 1})
    assert len(errors) >= 3  # 一次报全，不短路


def test_validate_not_a_mapping():
    assert validate_card(["不是映射"])


# ---------- 机制（全局共享池 library/mechanisms/） ----------

MECH = {"name": "蛊蚀", "frame": "skill", "text": "敌方式神气绝时结附。"}
MECH_SEAL = {"name": "加护", "frame": "seal", "text": "恢复2点生命。", "badge": "bless"}


@pytest.mark.parametrize("style", [1, 2, 3])
def test_inline_faction_style_store_round_trip(lib, style):
    create_project(lib, "山风")
    save_card(lib, "山风", "斩", {**FIGHT, "shikigami": "", "inline_faction_style": style})
    save_mechanism(lib, "蛊蚀", {**MECH, "inline_faction_style": style})
    card = load_card(lib, "山风", "斩")
    mechanism = load_mechanism(lib, "蛊蚀")
    if style == 1:
        assert "inline_faction_style" not in card and "inline_faction_style" not in mechanism
    else:
        assert card["inline_faction_style"] == style
        assert mechanism["inline_faction_style"] == style


@pytest.mark.parametrize("style", [0, 4, True])
def test_inline_faction_style_store_rejects_invalid_values(style):
    for data, validate in ((FIGHT, validate_card), (MECH, validate_mechanism)):
        errors = validate({**data, "inline_faction_style": style})
        assert any("inline_faction_style" in error and "必须是整数" in error
                   for error in errors), errors


def test_mechanism_round_trip(lib):
    path = save_mechanism(lib, "蛊蚀", MECH)
    assert path == lib / "mechanisms" / "蛊蚀.yaml"
    assert load_mechanism(lib, "蛊蚀") == with_today(MECH)
    assert list_mechanisms(lib) == [entry("蛊蚀", "蛊蚀")]


def test_mechanism_scope_round_trip_and_list_metadata(lib):
    create_project(lib, "山风")
    save_card(lib, "山风", "山风", SHIKIGAMI)
    save_mechanism(lib, "全局机制", {**MECH, "name": "全局机制"})
    save_mechanism(lib, "项目机制", {**MECH, "name": "项目机制",
                                   "global": False, "project": "山风"})
    save_mechanism(lib, "式神机制", {**MECH, "name": "式神机制", "global": False,
                                   "project": "山风", "shikigami": "山风"})
    listed = {item["name"]: item for item in list_mechanisms(lib)}
    assert "global" not in listed["全局机制"]
    assert listed["项目机制"]["global"] is False
    assert listed["项目机制"]["project"] == "山风"
    assert listed["项目机制"]["shikigami"] is None
    assert listed["式神机制"]["shikigami"] == "山风"


def test_non_global_mechanism_inherits_owner_release_date(lib):
    create_project(lib, "项目", "051", "20260101")
    for version_date in ("20260202", "20260103"):
        write_card_yaml(lib, "项目", f"甲@{version_date}",
                        {**SHIKIGAMI, "name": "甲", "version_date": version_date},
                        sub="shikigami")
    save_mechanism(lib, "式神机制", {**MECH, "name": "式神机制", "global": False,
                                   "project": "项目", "shikigami": "甲"})
    save_mechanism(lib, "项目机制", {**MECH, "name": "项目机制",
                                   "global": False, "project": "项目"})
    save_mechanism(lib, "显式日期", {**MECH, "name": "显式日期", "global": False,
                                   "project": "项目", "version_date": "20251212"})
    save_mechanism(lib, "全局机制", {**MECH, "name": "全局机制"})
    assert load_mechanism(lib, "式神机制")["version_date"] == "20260103"
    assert load_mechanism(lib, "项目机制")["version_date"] == "20260101"
    assert load_mechanism(lib, "显式日期")["version_date"] == "20251212"
    assert load_mechanism(lib, "全局机制")["version_date"] == TODAY


def test_mechanism_scope_validation(lib):
    create_project(lib, "山风")
    save_card(lib, "山风", "山风", SHIKIGAMI)
    for data, needle in [
        ({**MECH, "global": False}, "project"),
        ({**MECH, "global": True, "project": "山风"}, "全局"),
        ({**MECH, "global": "yes"}, "global"),
        ({**MECH, "global": False, "project": "不存在"}, "不存在"),
        ({**MECH, "global": False, "project": "山风", "shikigami": "不存在"}, "不存在"),
    ]:
        with pytest.raises((SchemaError, StoreError), match=needle):
            save_mechanism(lib, "非法", data)


def test_mechanism_scope_follows_project_and_shikigami_renames(lib):
    create_project(lib, "山风")
    save_card(lib, "山风", "山风", SHIKIGAMI)
    save_mechanism(lib, "式神机制", {**MECH, "name": "式神机制", "global": False,
                                   "project": "山风", "shikigami": "山风"})
    rename_project(lib, "山风", "森林")
    assert load_mechanism(lib, "式神机制")["project"] == "森林"
    save_card(lib, "森林", "山风", {**SHIKIGAMI, "name": "岚"})
    assert load_mechanism(lib, "式神机制")["shikigami"] == "岚"


def test_mechanisms_global_not_project(lib):
    """机制是全局共享池：不占项目列表，list_projects 不返回 mechanisms 目录。"""
    create_project(lib, "山风")
    save_mechanism(lib, "蛊蚀", MECH)
    assert list_projects(lib) == ["山风"]
    with pytest.raises(StoreError, match="保留"):
        create_project(lib, "mechanisms")
    with pytest.raises(StoreError, match="保留"):
        rename_project(lib, "山风", "mechanisms")


def test_mechanism_rename_renames_file(lib):
    save_mechanism(lib, "蛊蚀", MECH)
    path = save_mechanism(lib, "蛊蚀", {**MECH, "name": "魔蛊"})
    assert path.stem == "魔蛊"
    assert not (lib / "mechanisms" / "蛊蚀.yaml").exists()
    assert load_mechanism(lib, "魔蛊")["name"] == "魔蛊"
    assert list_mechanisms(lib) == [entry("魔蛊", "魔蛊")]


def test_mechanism_rename_conflict(lib):
    save_mechanism(lib, "蛊蚀", MECH)
    save_mechanism(lib, "加护", MECH_SEAL)
    with pytest.raises(SchemaError, match="已存在"):
        save_mechanism(lib, "蛊蚀", {**MECH, "name": "加护"})
    # 冲突报错后原文件保持不动
    assert load_mechanism(lib, "蛊蚀")["name"] == "蛊蚀"
    assert load_mechanism(lib, "加护")["name"] == "加护"


def test_mechanism_delete(lib):
    save_mechanism(lib, "蛊蚀", MECH)
    delete_mechanism(lib, "蛊蚀")
    assert list_mechanisms(lib) == []
    with pytest.raises(StoreError) as e:
        delete_mechanism(lib, "蛊蚀")
    assert e.value.code == "not_found"


def test_mechanism_load_not_found(lib):
    with pytest.raises(StoreError) as e:
        load_mechanism(lib, "不存在")
    assert e.value.code == "not_found"


def test_mechanism_name_injection_rejected(lib):
    with pytest.raises(StoreError) as e:
        save_mechanism(lib, "../evil", {**MECH, "name": "x"})
    assert e.value.code == "invalid_name"


def test_mechanism_save_validates_schema(lib):
    with pytest.raises(SchemaError, match="frame"):
        save_mechanism(lib, "蛊蚀", {**MECH, "frame": "gold"})
    assert list_mechanisms(lib) == []  # 校验不过不落盘


@pytest.mark.parametrize("mech", [
    MECH,
    MECH_SEAL,
    {"name": "最简", "frame": "skill"},  # text/badge 全可缺省
    {**MECH, "badge": None},             # badge 可显式留空
    {**MECH, "chars_per_line": 12},
])
def test_validate_mechanism_ok(mech):
    assert validate_mechanism(mech) == []


@pytest.mark.parametrize("mech, needle", [
    (["不是映射"], "映射"),
    ({"frame": "skill"}, "name"),                       # 缺关键字名
    ({**MECH, "name": "  "}, "name"),
    ({"name": "x"}, "frame"),                           # 缺框类型
    ({**MECH, "frame": "gold"}, "frame"),               # 非法框类型
    ({**MECH, "text": 1}, "text"),                      # 描述必须是字符串
    ({**MECH, "marks": ["unique"]}, "marks"),           # marks 已移除：白名单之外
    ({**MECH_SEAL, "badge": "gold"}, "badge"),          # 非法圆形角标
    ({**MECH, "badge": "bless"}, "badge"),              # badge 仅 seal 框可携带
    ({**MECH, "chars_per_line": 0}, "chars_per_line"),
    ({**MECH, "chars_per_line": -1}, "chars_per_line"),
    ({**MECH, "chars_per_line": 1.5}, "chars_per_line"),
    ({**MECH, "chars_per_line": True}, "chars_per_line"),
    ({**MECH, "未知字段": 1}, "未知字段"),
])
def test_validate_mechanism_rejects(mech, needle):
    errors = validate_mechanism(mech)
    assert errors, f"应判非法：{mech}"
    assert any(needle in e for e in errors), errors


# ---------- 版本日期与多版本（v1.6.0） ----------

from bwpdiy.store import (
    cleanup_unused_images,
    new_card_version,
    new_mechanism_version,
)


def test_version_date_schema(lib):
    assert validate_card({**FIGHT, "version_date": "20261025"}) == []
    assert validate_card({**FIGHT, "version_date": ""}) == []  # 空串=未填，保存时填当天
    assert "version_date" in str(validate_card({**FIGHT, "version_date": "20261301"}))
    assert "version_date" in str(validate_card({**FIGHT, "version_date": "20260230"}))
    assert "version_date" in str(validate_card({**FIGHT, "version_date": "2026/10/25"}))
    assert "version_date" in str(validate_card({**FIGHT, "version_date": 20261025}))
    assert validate_mechanism({**MECH, "version_date": "20261025"}) == []
    assert "version_date" in str(validate_mechanism({**MECH, "version_date": "昨天"}))


def test_list_cards_groups_by_id_and_name(lib):
    """id+name 均相同才归组；条目 stem=最新版本，count=版本数，versions 降序。"""
    create_project(lib, "山风")
    save_card(lib, "山风", "10030701", {**FIGHT, "id": "10030701", "version_date": "20260101"})
    save_card(lib, "山风", "10030701@20260201",
              {**FIGHT, "id": "10030701", "version_date": "20260201"})
    save_card(lib, "山风", "20030701", {**FIGHT, "id": "20030701"})  # 同名不同 id：不合并
    listed = list_cards(lib, "山风")["cards"]
    assert len(listed) == 2
    group = next(c for c in listed if c["id"] == "10030701")
    assert group["stem"] == "10030701@20260201" and group["count"] == 2
    assert [v["stem"] for v in group["versions"]] == ["10030701@20260201", "10030701"]
    assert [v["date"] for v in group["versions"]] == ["20260201", "20260101"]


def test_list_cards_versions_carry_deck_snapshot_metadata(lib):
    """历史卡组校验需要逐版本的稀有度和所属式神，不能只看最新版本。"""
    create_project(lib, "山风")
    save_card(lib, "山风", "山风", SHIKIGAMI)
    save_card(lib, "山风", "薰", {**SHIKIGAMI, "name": "薰"})
    save_card(lib, "山风", "斩", {**FIGHT, "version_date": "20260101"})
    save_card(lib, "山风", "斩@20260201",
              {**FIGHT, "id": "10510101", "rarity": "SR", "shikigami": "薰",
               "version_date": "20260201"})
    versions = list_cards(lib, "山风")["cards"][0]["versions"]
    assert versions[0] == {"stem": "斩@20260201", "date": "20260201", "type": "战斗",
                           "rarity": "SR", "shikigami": "薰",
                           "shikigami1": None, "shikigami2": None}
    assert versions[1] == {"stem": "斩", "date": "20260101", "type": "战斗", "rarity": "R",
                           "shikigami": "山风", "shikigami1": None, "shikigami2": None}


def test_entity_shikigami_schema_and_derived_group_stats(lib):
    """小卡覆盖字段须为觉醒卡字符串，衍生式神分组携带最新身材。"""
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
        "id": "10050999", "power": 2, "health": 6, "version_date": "20260101",
    })
    save_card(lib, "测试", "衍生式神@20260102", {
        **SHIKIGAMI, "name": "衍生式神", "shikigami": "山风",
        "id": "10050999", "power": 4, "health": 8, "version_date": "20260102",
    })
    derived = next(g for g in list_cards(lib, "测试")["cards"]
                   if g["name"] == "衍生式神")
    assert derived["stem"] == "衍生式神@20260102"
    assert (derived["power"], derived["health"]) == (4, 8)


def test_save_propagates_shared_layout_and_artwork(lib):
    """同组共享布局、大卡与小卡卡图：保存任一版本同步，键删除同样同步。"""
    create_project(lib, "山风")
    card = {**FIGHT, "id": "19999999", "shikigami": ""}
    save_card(lib, "山风", "斩", card)
    save_card(lib, "山风", "斩@20260102", {**card, "version_date": "20260102"})
    v2 = {**card, "version_date": "20260102",
          "layout": {"elements": {"name": {"pos": [1, 2]}}},
          "artwork": {"images": [{"path": "a.png", "offset_x": 5}]},
          "entity_art": {"offset_x": 7, "offset_y": -3, "scale": 1.2, "rotate": 15}}
    save_card(lib, "山风", "斩@20260102", v2)
    old = load_card(lib, "山风", "斩")
    for field in ("layout", "artwork", "entity_art"):
        assert old[field] == v2[field]
    save_card(lib, "山风", "斩", card)
    new = load_card(lib, "山风", "斩@20260102")
    for field in ("layout", "artwork", "entity_art"):
        assert field not in new


def test_save_prunes_fixed_default_configuration(lib):
    """固定默认值不落盘；卡牌内容字段与动态布局覆盖不按其界面缺省误删。"""
    import bwpdiy.store as store

    create_project(lib, "项目", "051")
    card = {**SHIKIGAMI, "id": "105101", "power": 0, "health": 0,
            "frame_variant": "norm", "level_color": "yellow", "faction_style": 2,
            "inline_faction_style": 1, "text_layout": "smart", "text_font_size": 24,
            "artwork": {"images": [{"path": "105101.png", "offset_x": 0,
                                    "offset_y": 0, "scale": 1, "rotate": 0}]},
            "portrait": {"offset_x": 0, "offset_y": 0, "scale": 1,
                         "rotate": 0, "frame": True},
            "entity_art": {"offset_x": 0, "offset_y": 0, "scale": 1, "rotate": 0}}
    save_card(lib, "项目", "式神", card)
    saved = load_card(lib, "项目", "式神")
    for field in ("frame_variant", "level_color", "faction_style", "inline_faction_style",
                  "text_layout", "text_font_size", "artwork", "portrait", "entity_art"):
        assert field not in saved
    assert saved["power"] == 0 and saved["health"] == 0

    store.save_project_id(lib, "项目", "051", "")
    project_path = lib / "项目" / "project.yaml"
    assert yaml.safe_load(project_path.read_text(encoding="utf-8")) == {"id": "051"}
    save_mechanism(lib, "机制", {"name": "机制", "frame": "skill", "text": "",
                                 "global": True, "inline_faction_style": 1,
                                 "badge": None, "chars_per_line": 12})
    raw_mech = yaml.safe_load((lib / "mechanisms" / "机制.yaml").read_text(encoding="utf-8"))
    for field in ("global", "inline_faction_style", "badge"):
        assert field not in raw_mech
    assert raw_mech["chars_per_line"] == 12  # 缺省按布局计算，12 是显式覆盖而非固定默认值


def test_field_portrait_default_scale_is_contextual(lib):
    create_project(lib, "项目", "051")
    base = {**FIELD, "shikigami": ""}
    save_card(lib, "项目", "默认小图", {**base, "name": "默认小图", "id": "19999999",
                                      "portrait": {"scale": 2, "offset_x": 0, "frame": True,
                                                   "icon": True, "number": True, "glow": True}})
    save_card(lib, "项目", "自定义小图", {**base, "name": "自定义小图", "id": "19999998",
                                       "portrait": {"scale": 1, "offset_y": 0, "icon": False,
                                                    "number": False, "glow": False}})
    assert "portrait" not in load_card(lib, "项目", "默认小图")
    assert load_card(lib, "项目", "自定义小图")["portrait"] == {"scale": 1}


def test_field_accepts_independent_portrait_schema():
    assert validate_card({**FIELD, "portrait": {"offset_x": 4, "scale": 1.2,
                                                "icon": False, "number": True,
                                                "glow": False}}) == []
    assert any("portrait" in error for error in validate_card(
        {**FIGHT, "portrait": {"scale": 1.2}}))
    assert any("portrait.glow" in error for error in validate_card(
        {**FIELD, "portrait": {"glow": "off"}}))
    assert any("portrait.icon" in error for error in validate_card(
        {**SHIKIGAMI, "portrait": {"icon": False}}))


def test_save_propagates_shared_portrait_for_field(lib):
    """幻境同组版本共享独立小图变换，删除配置也同步。"""
    create_project(lib, "山风")
    card = {**FIELD, "id": "19999999", "shikigami": ""}
    save_card(lib, "山风", "幻境", card)
    save_card(lib, "山风", "幻境@20260102", {**card, "version_date": "20260102"})
    portrait = {"offset_x": 7, "offset_y": -3, "scale": 1.2}
    save_card(lib, "山风", "幻境@20260102",
              {**card, "version_date": "20260102", "portrait": portrait})
    assert load_card(lib, "山风", "幻境")["portrait"] == portrait
    save_card(lib, "山风", "幻境", card)
    assert "portrait" not in load_card(lib, "山风", "幻境@20260102")


def test_card_limit_counts_groups(lib, monkeypatch):
    """数量限制按组计：同组新版本不重复占名额。"""
    import bwpdiy.store.projects as projects
    monkeypatch.setattr(projects, "MAX_CARDS", 1)
    create_project(lib, "山风")
    save_card(lib, "山风", "斩", {**FIGHT, "shikigami": ""})
    with pytest.raises(StoreError, match="上限"):
        save_card(lib, "山风", "烈", {**SPELL, "shikigami": ""})
    path = new_card_version(lib, "山风", "斩", "20260102")
    assert path.name == "斩@20260102.yaml"  # 同组新版本不受组数限制


def test_version_date_change_renames_at_stem(lib):
    """带 @ 文件改日期→重命名；无 @ 旧文件不因日期改名；目标冲突拒绝。"""
    create_project(lib, "山风")
    fight = {**FIGHT, "id": "19999999", "shikigami": ""}
    spell = {**SPELL, "id": "19999998", "shikigami": ""}
    save_card(lib, "山风", "斩@20260101", {**fight, "version_date": "20260101"})
    path, _ = save_card(lib, "山风", "斩@20260101", {**fight, "version_date": "20260301"})
    assert path.name == "斩@20260301.yaml"
    assert not (lib / "山风" / "cards" / "斩@20260101.yaml").exists()
    save_card(lib, "山风", "烈", spell)
    path, _ = save_card(lib, "山风", "烈", {**spell, "version_date": "20260401"})
    assert path.name == "烈.yaml"  # 无 @ 不迁移命名
    save_card(lib, "山风", "斩@20260501", {**fight, "version_date": "20260501"})
    with pytest.raises(SchemaError, match="已存在"):
        save_card(lib, "山风", "斩@20260501", {**fight, "version_date": "20260301"})


def test_new_card_version_copies_latest(lib):
    create_project(lib, "山风")
    card = {**FIGHT, "id": "19999999", "shikigami": ""}
    save_card(lib, "山风", "斩", {**card, "version_date": "20260101", "power+": 1})
    save_card(lib, "山风", "斩@20260201", {**card, "version_date": "20260201", "power+": 9})
    path = new_card_version(lib, "山风", "斩", "20260301")  # 传入旧版 stem 也复制最新版
    data = load_card(lib, "山风", path.stem)
    assert data["power+"] == 9 and data["version_date"] == "20260301"
    with pytest.raises(StoreError, match="已存在"):
        new_card_version(lib, "山风", "斩", "20260301")
    path = new_card_version(lib, "山风", "斩", "")  # 留空取当天
    assert path.stem.endswith(f"@{TODAY}")


def test_mechanism_versions(lib):
    save_mechanism(lib, "蛊蚀", {**MECH, "version_date": "20260101"})
    path = new_mechanism_version(lib, "蛊蚀", "20260201")
    assert path.name == "蛊蚀@20260201.yaml"
    listed = list_mechanisms(lib)
    assert len(listed) == 1 and listed[0]["count"] == 2
    assert listed[0]["stem"] == "蛊蚀@20260201"
    # 带 @ 文件改日期重命名；改机制名同理
    path = save_mechanism(lib, "蛊蚀@20260201",
                          {**MECH, "version_date": "20260301"})
    assert path.name == "蛊蚀@20260301.yaml"
    path = save_mechanism(lib, "蛊蚀@20260301",
                          {**MECH, "name": "魔蛊", "version_date": "20260301"})
    assert path.name == "魔蛊@20260301.yaml"
    with pytest.raises(StoreError, match="已存在"):
        new_mechanism_version(lib, "魔蛊@20260301", "20260301")


def test_mechanism_scope_is_shared_across_versions(lib):
    create_project(lib, "山风")
    save_mechanism(lib, "蛊蚀", {**MECH, "version_date": "20260101",
                               "global": False, "project": "山风"})
    new_mechanism_version(lib, "蛊蚀", "20260201")
    save_mechanism(lib, "蛊蚀@20260201",
                   {**MECH, "version_date": "20260201", "global": True})
    old = load_mechanism(lib, "蛊蚀")
    assert old.get("global", True) is True and "project" not in old


def test_blank_mechanism_date_is_saved_as_compact_yyyymmdd(lib):
    path = save_mechanism(lib, "蛊蚀", {**MECH, "version_date": ""})
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert raw["version_date"] == TODAY and "-" not in raw["version_date"]


def test_new_mechanism_version_rejects_missing_name(lib):
    mdir = lib / "mechanisms"
    mdir.mkdir(parents=True)
    (mdir / "坏.yaml").write_text("frame: skill\ntext: ''\n", encoding="utf-8")
    with pytest.raises(StoreError, match="缺少有效名称"):
        new_mechanism_version(lib, "坏", "20260101")


def test_cleanup_unused_images(lib):
    create_project(lib, "山风")
    images = lib / "山风" / "images"
    save_card(lib, "山风", "斩",
              {**FIGHT, "shikigami": "", "artwork": {"images": [{"path": "used.png"}]}})
    save_card(lib, "山风", "烈", {**SPELL, "id": "19999998", "shikigami": ""})
    for name in ("used.png", "19999998.png", "orphan.png", "orphan.jpg"):
        (images / name).write_bytes(b"x")
    (images / "notes.txt").write_text("keep", encoding="utf-8")
    deleted = cleanup_unused_images(lib)
    assert sorted(d.replace("\\", "/") for d in deleted) == ["山风/images/orphan.jpg", "山风/images/orphan.png"]
    assert (images / "used.png").is_file() and (images / "19999998.png").is_file()
    assert (images / "notes.txt").is_file()  # 非图片不动


@pytest.mark.parametrize("content", ["name: [unterminated", b"\xff\xfe\x00invalid-utf8"])
def test_cleanup_preserves_all_images_when_any_yaml_is_broken(lib, content):
    """损坏或不可解码 YAML 不可按“无引用”处理：跳过清理，避免二次数据损失。"""
    create_project(lib, "山风")
    save_card(lib, "山风", "斩",
              {**FIGHT, "shikigami": "", "artwork": {"images": [{"path": "used.png"}]}})
    images = lib / "山风" / "images"
    (images / "used.png").write_bytes(b"used")
    (images / "orphan.png").write_bytes(b"orphan")
    path = lib / "山风" / "cards" / "斩.yaml"
    path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
    assert list_cards(lib, "山风")["cards"][0]["name"] is None
    assert cleanup_unused_images(lib) == []
    assert (images / "used.png").is_file() and (images / "orphan.png").is_file()


def test_cleanup_normalizes_relative_artwork_paths(lib):
    """sub/../used.png 与 used.png 是同一引用，路径未归一不得误删。"""
    create_project(lib, "山风")
    save_card(lib, "山风", "斩",
              {**FIGHT, "shikigami": "", "artwork": {"images": [{"path": "sub/../used.png"}]}})
    images = lib / "山风" / "images"
    (images / "used.png").write_bytes(b"used")
    (images / "orphan.png").write_bytes(b"orphan")
    deleted = cleanup_unused_images(lib)
    assert [Path(d).name for d in deleted] == ["orphan.png"]
    assert (images / "used.png").is_file()


def test_shikigami_rename_failure_rolls_back_references(lib, monkeypatch):
    """主卡写盘失败时，已改写的引用也必须回滚，不能留下悬空新名。"""
    from bwpdiy.store import projects
    create_project(lib, "山风")
    save_card(lib, "山风", "旧名", {**SHIKIGAMI, "name": "旧名"})
    save_card(lib, "山风", "斩", {**FIGHT, "shikigami": "旧名"})
    original = projects._dump_yaml

    def fail_main(path, data):
        if path.name == "旧名.yaml" and data.get("name") == "新名":
            raise OSError("模拟主文件写盘失败")
        return original(path, data)

    monkeypatch.setattr(projects, "_dump_yaml", fail_main)
    with pytest.raises(OSError, match="模拟主文件"):
        save_card(lib, "山风", "旧名", {**SHIKIGAMI, "name": "新名"})
    assert load_card(lib, "山风", "旧名")["name"] == "旧名"
    assert load_card(lib, "山风", "斩")["shikigami"] == "旧名"


def test_list_cards_treats_malformed_group_key_as_broken_entry(lib):
    """手改 name 为列表时仅该文件标损坏，不得让 unhashable 值拖垮项目列表。"""
    create_project(lib, "山风")
    (lib / "山风" / "cards" / "bad.yaml").write_text("name: [坏, 列表]\ntype: 战斗\n", encoding="utf-8")
    listed = list_cards(lib, "山风")["cards"]
    assert len(listed) == 1 and listed[0]["stem"] == "bad" and listed[0]["name"] is None


def test_schema_rejects_nonfinite_layout_values_and_overlong_stats(lib):
    """NaN/Infinity 与超 10 位数值在保存前拒绝，避免异常渲染/巨量分配。"""
    base = {**SHIKIGAMI, "artwork": {"images": [{"scale": float("nan")}]}}
    assert any("scale" in e for e in validate_card(base))
    assert any("offset_x" in e for e in validate_card(
        {**SHIKIGAMI, "portrait": {"offset_x": float("inf")}}))
    assert any("layout" in e for e in validate_card(
        {**SHIKIGAMI, "layout": {"elements": {"name": {"pos": [float("inf"), 0]}}}}))
    assert validate_card({**SHIKIGAMI, "power": 10 ** 10 - 1}) == []
    assert any("10 位" in e for e in validate_card({**SHIKIGAMI, "power": 10 ** 10}))


def test_shorthand_id_expands_with_shikigami(lib):
    """两位 id 简写（v1.6.2）：有所属式神且其 id 为 6 位时保存展开为全长。"""
    create_project(lib, "山风")
    save_card(lib, "山风", "100307", {**SHIKIGAMI, "id": "100307"})
    save_card(lib, "山风", "斩", {**FIGHT, "id": "01"})
    assert load_card(lib, "山风", "斩")["id"] == "10030701"
    save_card(lib, "山风", "共鸣", {**ASSIST, "id": "02"})  # 协战双式神前缀歧义：不展开
    assert load_card(lib, "山风", "共鸣")["id"] == "02"
    save_card(lib, "山风", "中立", {**FIGHT, "name": "中立", "shikigami": "", "id": "03"})
    assert load_card(lib, "山风", "中立")["id"] == "03"  # 无所属式神：不展开
    save_card(lib, "山风", "200307", {**SHIKIGAMI, "name": "薰", "id": "abc"})
    save_card(lib, "山风", "烈", {**SPELL, "shikigami": "薰", "id": "04"})
    assert load_card(lib, "山风", "烈")["id"] == "04"  # 式神 id 非 6 位：不展开
    save_card(lib, "山风", "斩", {**FIGHT, "id": "10030701"})  # 全长：原样
    assert load_card(lib, "山风", "斩")["id"] == "10030701"
