import io
import json
import sqlite3
from collections.abc import AsyncIterator
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from PIL import Image

from habitus.api import create_app
from habitus.cli import dispatch, parser
from habitus.config import Config
from habitus.db import connect
from habitus.snapshot import read


@pytest.fixture
async def api(cfg: Config) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=create_app(cfg, background=False))
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        yield client


@pytest.mark.anyio
async def test_api_writes_and_filters(api: httpx.AsyncClient, cfg: Config) -> None:
    assert (await api.get("/")).status_code == 200
    buf = io.BytesIO()
    Image.new("RGB", (32, 32)).save(buf, "PNG")
    key = (await api.post("/api/photos", files={"file": ("test.png", buf.getvalue())})).json()[
        "photo"
    ]
    assert (await api.get("/thumbs/" + key)).headers["content-type"] == "image/jpeg"
    data = {
        "name": "Écru Shirt",
        "category": "shirt",
        "colours": ["Ivory"],
        "fibre": "Poplin",
        "photo": key,
    }
    response = await api.post("/api/items", json=data)
    assert response.status_code == 201 and response.json()["slug"] == "ecru-shirt"
    assert (
        await api.get("/api/items?category=shirt&colour=ivory&fibre=pop&register=work&q=cru")
    ).json()
    assert not (await api.get("/api/items?category=shoes")).json()
    assert (await api.patch("/api/items/ecru-shirt", json={"price": 100})).status_code == 200
    assert (await api.get("/api/items/ecru-shirt")).json()["price"] == 100
    assert (await api.delete("/api/items/ecru-shirt")).status_code == 200
    assert not read(cfg)["items"]


@pytest.mark.anyio
async def test_preview_wear_save_render(api: httpx.AsyncClient, cfg: Config) -> None:
    data = {"format": "csv", "text": "name,type\nTop,shirt\nBoots,shoes\nSock,accessory"}
    assert (await api.post("/api/import", json=data)).json()["valid"]
    assert not (await api.get("/api/snapshot")).json()["items"]
    result = await api.post("/api/import", json={**data, "commit": True})
    assert result.json()["committed"]
    assert (
        await api.post("/api/wear-outfit", json={"items": ["top", "missing"]})
    ).status_code == 404
    assert not read(cfg)["wear_log"]
    payload = {"items": ["top", "boots"], "register": "work"}
    assert (await api.post("/api/wear-outfit", json=payload)).json() == {"count": 2}
    assert len(read(cfg)["wear_log"]) == 2
    assert (
        await api.post("/api/save-outfit", json={**payload, "name": "Monochrome"})
    ).status_code == 201
    assert (await api.post("/api/render", json={"outfit_id": 1})).status_code == 202
    assert (await api.get("/api/renders")).json()[0]["status"] == "queued"
    assert (await api.delete("/api/items/top")).status_code == 409
    fresh = (await api.post("/api/refresh")).json()
    assert fresh["outfits"][0]["items"] == payload["items"]
    assert fresh == read(cfg)


@pytest.mark.anyio
async def test_crud_and_archival(api: httpx.AsyncClient) -> None:
    await api.post("/api/items", json={"name": "Hat", "category": "accessory"})
    for table, initial, change in [
        ("care", {"item": "hat", "kind": "clean"}, {"detail": "By hand"}),
        ("shopping", {"item": "Boots", "price": 130}, {"status": "approved"}),
    ]:
        route = "/api/" + table
        assert (await api.post(route, json=initial)).status_code == 201
        assert (await api.patch(route + "/1", json=change)).status_code == 200
        assert change.items() <= (await api.get(route + "/1")).json().items()
        assert (await api.delete(route + "/1")).status_code == 200
    assert (await api.get("/api/care")).json()["cancelled"]
    assert (await api.get("/api/shopping")).json()[0]["status"] == "dropped"


@pytest.mark.anyio
async def test_rejections_and_locked_database(api: httpx.AsyncClient) -> None:
    for path, data in (
        ("items", {}),
        ("items", {"slug": "../bad", "name": "x", "category": "knit"}),
        ("shopping", {"item": "x", "url": "javascript:alert(1)"}),
        ("import", {"format": "json", "text": "[!"}),
    ):
        assert (await api.post("/api/" + path, json=data)).status_code == 422
    assert (await api.post("/api/photos", files={"file": ("bad", "oops")})).status_code == 422
    assert (
        await api.post("/api/refresh", headers={"origin": "https://example.com"})
    ).status_code == 403
    assert (await api.get("/api/snapshot", headers={"host": "public.example"})).status_code == 403
    assert (await api.get("/data/habitus.sqlite3")).status_code == 404
    with patch("habitus.api.connect", side_effect=sqlite3.OperationalError("locked")):
        assert (await api.post("/api/items", json={})).status_code == 503
    assert (await api.get("/api/snapshot")).status_code == 200


def test_cli(cfg: Config, tmp_path: Path) -> None:
    def command(*args: str) -> object:
        return dispatch(parser().parse_args(args), cfg)

    path = tmp_path / "one.json"
    path.write_text(json.dumps({"name": "Blue", "category": "shirt"}))
    assert command("add", str(path))["committed"]
    command("wear", "blue", "work")
    assert command("show", "blue")["state"] == "worn"
    command("home", "blue")
    command("at", "blue", "storage")
    assert command("list", "shirt")[0]["location"] == "storage"
    command("save-look", "Day", "work", "blue")
    command("render", "all", "--enqueue-only")
    assert command("renders")[0]["status"] == "queued"
    assert command("stats")["count"] == 1
    with connect(cfg) as db:
        assert db.execute("SELECT count(*) FROM wear_log").fetchone()[0] == 1
