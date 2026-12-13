"""作品/卡库备份格式与合并导入测试；全部使用临时 library，不触碰真实创作数据。"""

import base64
from copy import deepcopy
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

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
        export_library_backup(source_library, {})
