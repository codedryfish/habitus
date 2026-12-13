import json
import os
import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from habitus.config import Config
from habitus.db import connect, find, migrate, rows
from habitus.ingest import ingest, photo
from habitus.records import heal, put_item, select
from habitus.snapshot import read, recompute
from seed_demo import seed


def test_migrations_repeat_wal_and_constraints(cfg: Config) -> None:
    migrate(cfg)
    with connect(cfg) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert {r["name"] for r in rows(db, "PRAGMA index_list(wear_log)")} >= {
            "wear_day",
            "wear_item",
        }
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO wear_log(item_id,day,register) VALUES(5,'2025-01-01','work')")


def test_csv_aliases_and_partial_idempotent_update(cfg: Config) -> None:
    text = "\ufeffItem name,Type,Color,Fabric,Cost,Purchase Date\nNavy Tee,Shirt,Navy|White,Cotton,5,2024-04-30"
    with connect(cfg, write=True) as db:
        preview = ingest(db, cfg, text, "csv")
        assert preview["valid"] and not rows(db, "SELECT * FROM items")
        assert preview["rows"][0]["data"]["colours"] == ["Navy", "White"]
        for _ in range(2):
            assert ingest(db, cfg, text, "csv", commit=True)["committed"]
        assert len(rows(db, "SELECT * FROM items")) == 1
        ingest(db, cfg, '[{"slug":"navy-tee","price":7}]', "json", commit=True)
        item = find(db, "items", "navy-tee")
        assert item["price"] == 7 and item["fibre"] == "Cotton"


@pytest.mark.parametrize(
    "bad", ["too,few", "Two,shoes,-1", "One,shirt,30", "Two,invalid,5", "Two,shirt,nan"]
)
def test_bad_row_never_commits_good_rows(cfg: Config, bad: str) -> None:
    with connect(cfg, write=True) as db:
        result = ingest(db, cfg, f"Name,category,price\nOne,shirt,30\n{bad}", "csv", commit=True)
        assert result["rows"][1]["error"]
        assert not result["committed"] and not rows(db, "SELECT * FROM items")


@pytest.mark.parametrize(
    "extra",
    [
        {"photo": "/etc/passwd"},
        {"care_class": "ice"},
        {"purchased": "2025-02-29"},
        {"register": "bad"},
        {"typo": 1},
    ],
)
def test_reject_invalid_fields(cfg: Config, extra: dict) -> None:
    with connect(cfg) as db:
        assert not ingest(
            db, cfg, json.dumps({"name": "One", "category": "shirt", **extra}), "json"
        )["valid"]


def test_thumbnail_and_local_file_preview(cfg: Config, tmp_path: Path) -> None:
    path = tmp_path / "test.png"
    Image.new("RGB", (2500, 1200)).save(path)
    data = "name,category,photo\nCoat,outerwear,test.png"
    with connect(cfg, write=True) as db:
        assert ingest(db, cfg, data, "csv", local_dir=tmp_path)["valid"]
        assert not list((cfg.data / "photos").iterdir())
        assert ingest(db, cfg, data, "csv", commit=True, local_dir=tmp_path)["committed"]
        key = find(db, "items", "coat")["photo"]
    for folder, size in (("thumbs", 520), ("photos", 2200)):
        with Image.open(cfg.data / folder / key) as im:
            assert im.width == size
    with pytest.raises(ValueError):
        photo(cfg, b"not an image")


def test_heal_and_daily_uniqueness(cfg: Config) -> None:
    with connect(cfg, write=True) as db:
        slug = put_item(db, cfg, {"name": "One", "category": "shirt"})
        for _ in range(2):
            select(db, cfg, {"items": [slug], "weather": "rain", "note": "lunch"})
        assert len(rows(db, "SELECT * FROM wear_log")) == 1
        assert find(db, "items", slug)["location"] == "in-transit"
        db.execute("UPDATE wear_log SET day='2026-01-13'")
        assert heal(db, cfg) == 0
        db.execute("UPDATE wear_log SET day='2026-01-12'")
        assert heal(db, cfg) == 1
        assert heal(db, cfg) == 0
        i = find(db, "items", slug)
        assert (i["location"], i["state"]) == ("home", "in-wardrobe")


def test_atomic_interrupted_publication(cfg: Config) -> None:
    previous = recompute(cfg)
    replace = os.replace

    def fail(src: Path, dst: Path) -> None:
        if dst.name == "snapshot.json":
            assert Path(src).parent == dst.parent
            raise OSError("disk full")
        replace(src, dst)

    with connect(cfg, write=True) as db:
        put_item(db, cfg, {"name": "New", "category": "knit"})
    with patch("habitus.db.os.replace", side_effect=fail), pytest.raises(OSError):
        recompute(cfg)
    assert read(cfg) == previous
    assert len(recompute(cfg)["items"]) == 1


def test_stats_currency_and_windows(cfg: Config) -> None:
    with connect(cfg, write=True) as db:
        put_item(
            db,
            cfg,
            {"name": "Knit", "category": "knit", "price": 120, "colours": ["Navy", "Ivory"]},
        )
        put_item(db, cfg, {"name": "Tee", "category": "shirt", "price": 20, "currency": "EUR"})
        for day in ["2026-01-14", "2026-01-01", "2025-12-16", "2025-12-15"]:
            select(db, cfg, {"items": ["knit"], "day": day})
    data = recompute(cfg)
    stats = data["stats"]
    assert stats["value"] == {"GBP": 120, "EUR": 20}
    assert stats["needs_data"] == ["knit", "tee"]
    assert stats["cost_per_wear"] == ["knit"] and data["items"][0]["cpw"] == 30
    assert data["items"][0]["recent_wears"] == 3
    assert len(stats["cadence"]) == 14 and sum(i["wears"] for i in stats["cadence"]) == 2
    assert stats["palette"] == {"navy": 1, "unknown": 1}


def test_demo_and_template(cfg: Config) -> None:
    seed(cfg)
    data = read(cfg)
    assert len(data["items"]) == 30 and len(data["outfits"]) == 3
    assert all((cfg.data / "thumbs" / i["photo"]).exists() for i in data["items"])
    with pytest.raises(ValueError):
        seed(cfg)
    with connect(cfg, write=True) as db:
        csv = Path("habitus/static/template.csv").read_text()
        assert ingest(db, cfg, csv, "csv", commit=True)["committed"]
    assert recompute(cfg)["stats"]["count"] == 32
