import io
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
import pytest
from PIL import Image

from habitus import inbox
from habitus.api import create_app
from habitus.cli import dispatch, parser
from habitus.config import Config
from habitus.db import Missing, connect, migrate, rows
from habitus.records import put_item
from habitus.snapshot import read, recompute, refresh_inbox
from habitus.vision import LocalVision


def picture(colour: str = "navy") -> bytes:
    file = io.BytesIO()
    meta = Image.Exif()
    meta[271] = "Private camera"
    Image.new("RGB", (900, 680), colour).save(file, "PNG", exif=meta)
    return file.getvalue()


def test_staged_photos_are_private_drafts(cfg: Config) -> None:
    baseline = recompute(cfg)
    with patch(
        "habitus.weather.forecast", side_effect=AssertionError("No requests for draft edits")
    ):
        assert inbox.stage(cfg, picture(), "../navy-jeans.png") == {"id": 1}
        assert inbox.stage(cfg, picture(), "different.png") == {"duplicate": "inbox", "id": 1}
        draft = refresh_inbox(cfg)["photos"][0]
    assert (draft["name"], draft["filename"]) == ("Navy trousers", "navy-jeans.png")
    assert draft["category"] == "bottom"
    assert not (cfg.data / "photos" / draft["photo"]).exists()
    with Image.open(cfg.data / "inbox" / "thumbs" / draft["photo"]) as im:
        assert im.width == 520 and 271 not in im.getexif()
    for key in ("stats", "items", "proposals", "care", "shopping"):
        assert read(cfg)[key] == baseline[key]
    migrate(cfg)
    assert recompute(cfg)["inbox"]["photos"] == [draft]
    assert inbox.finish(cfg, [1], accept=False) == []
    assert not list((cfg.data / "inbox").glob("*/*.jpg"))


def test_atomic_batch_no_overwrite_and_idempotency(cfg: Config) -> None:
    with connect(cfg, write=True) as db:
        put_item(db, cfg, {"name": "Navy shirt", "category": "shirt", "price": 35})
    inbox.stage(cfg, picture(), "shirt.png")
    inbox.stage(cfg, picture("#000082"), "IMG_1234.png")
    with pytest.raises(ValueError, match="category"):
        inbox.finish(cfg, [1, 2], accept=True)
    assert recompute(cfg)["stats"]["count"] == 1
    assert len(read(cfg)["inbox"]["photos"]) == 2
    inbox.change(cfg, [1, 2], {"category": "shirt", "register": "street", "brand": "My label"})
    assert inbox.finish(cfg, [1, 2], accept=True) == ["navy-shirt-2", "navy-shirt-3"]
    data = recompute(cfg)
    assert len(data["items"]) == 3 and not data["inbox"]["photos"]
    assert data["stats"]["value"] == {"GBP": 35}
    assert sum(v["register"] == "street" for v in data["items"]) == 2
    assert inbox.stage(cfg, picture(), "IMG.png")["duplicate"] == "wardrobe"
    with pytest.raises(Missing):
        inbox.finish(cfg, [1, 2], accept=True)
    assert len(list((cfg.data / "photos").glob("*.jpg"))) == 2
    assert not list((cfg.data / "inbox").glob("*/*.jpg"))


def test_local_analysis_never_overwrites_manual_corrections(cfg: Config) -> None:
    cfg = replace(cfg, vision_model=cfg.data)
    inbox.stage(cfg, picture(), "IMG.png")
    assert refresh_inbox(cfg)["photos"][0]["status"] == "queued"

    def describe(path: Path) -> dict:
        assert path.parent == cfg.data / "inbox" / "thumbs"
        assert read(cfg)["inbox"]["photos"][0]["status"] == "analysing"
        inbox.change(cfg, [1], {"category": "knit", "colours": ["Ivory"], "name": "My jumper"})
        return {
            "category": "shirt",
            "name": "blue tee",
            "colour": "navy",
            "brand": "Fake",
            "price": 100,
        }

    model = Mock(spec=LocalVision)
    model.describe.side_effect = describe
    assert inbox.analyse_next(cfg, model)
    draft = read(cfg)["inbox"]["photos"][0]
    assert draft["status"] == "ready" and draft["name"] == "My jumper"
    assert draft["colours"] == ["Ivory"] and draft["category"] == "knit"
    assert "subcategory" not in draft and "price" not in draft and "brand" not in draft
    assert not inbox.analyse_next(cfg, model)
    model.release_if_idle.assert_called_once()


def test_failed_and_interrupted_analysis_is_recoverable(cfg: Config) -> None:
    cfg = replace(cfg, vision_model=cfg.data)
    inbox.stage(cfg, picture(), "IMG.png")
    with connect(cfg, write=True) as db:
        db.execute("UPDATE photo_drafts SET status='analysing'")
    model = Mock(spec=LocalVision)
    model.describe.side_effect = [
        TimeoutError(),
        {"category": "jacket", "name": "blazer", "colour": "navy", "fibre": "silk"},
    ]
    assert inbox.analyse_next(cfg, model)
    assert read(cfg)["inbox"]["photos"][0]["status"] == "failed"
    inbox.retry(cfg, [1])
    assert inbox.analyse_next(cfg, model)
    draft = read(cfg)["inbox"]["photos"][0]
    assert draft["name"] == "Navy blazer" and "fibre" not in draft
    assert inbox.finish(cfg, [1], accept=True) == ["navy-blazer"]


def test_uncertain_photos_require_review(cfg: Config) -> None:
    cfg = replace(cfg, vision_model=cfg.data)
    inbox.stage(cfg, picture(), "shirt.png")
    model = Mock(spec=LocalVision)
    model.describe.return_value = {"category": "unknown", "name": "random"}
    assert inbox.analyse_next(cfg, model)
    assert not read(cfg)["inbox"]["photos"][0]["category"]
    with pytest.raises(ValueError, match="category"):
        inbox.finish(cfg, [1], accept=True)
    with pytest.raises(ValueError, match="register"):
        inbox.change(cfg, [1], {"register": "never"})
    with pytest.raises(ValueError):
        inbox.change(cfg, [1], {"photo": "../invalid"})
    with connect(cfg) as db:
        assert not rows(db, "SELECT * FROM items")


def test_cli_photo_folder_and_selection(cfg: Config, tmp_path: Path) -> None:
    def run(*args: str) -> object:
        return dispatch(parser().parse_args(["inbox", *args]), cfg)

    (tmp_path / "one.png").write_bytes(picture("brown"))
    (tmp_path / "two.png").write_bytes(picture("black"))
    assert len(run("add", str(tmp_path))["results"]) == 2
    assert (
        run("edit", "1", "2", "--fields", '{"category":"shoes"}')["photos"][0]["category"]
        == "shoes"
    )
    assert run("accept", "1")["slugs"]
    assert not run("discard", "2")["photos"]
    assert run()["photos"] == []


@pytest.mark.anyio
async def test_photo_api(cfg: Config) -> None:
    transport = httpx.ASGITransport(app=create_app(cfg, background=False))
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as api:
        endpoint = "/api/inbox"
        assert (await api.post(endpoint, files={"file": ("bad.jpg", b"bad")})).status_code == 422
        for i, colour in enumerate(["navy", "white"], 1):
            response = await api.post(endpoint, files={"file": (f"IMG_{i}.png", picture(colour))})
            assert response.json() == {"id": i}
        assert (await api.get("/api/items")).json() == []
        data = (await api.get(endpoint)).json()
        assert len(data["photos"]) == 2
        key = data["photos"][0]["photo"]
        assert (await api.get("/drafts/thumbs/" + key)).status_code == 200
        assert (await api.post(endpoint + "/accept", json={"ids": [1]})).status_code == 422
        response = await api.patch(
            endpoint, json={"ids": [1, 2], "fields": {"category": "shirt", "register": "social"}}
        )
        assert response.json()["photos"][0]["register"] == "social"
        assert (await api.post(endpoint + "/accept", json={"ids": [1]})).json()["slugs"] == [
            "navy-shirt"
        ]
        assert (await api.get("/thumbs/" + key)).status_code == 200
        assert (await api.get("/drafts/thumbs/" + key)).status_code == 404
        assert (await api.request("DELETE", endpoint, json={"ids": [2]})).json()["photos"] == []
        assert len((await api.get("/api/items")).json()) == 1
