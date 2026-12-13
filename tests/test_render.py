import io
import json
from unittest.mock import patch

import httpx
import pytest
from PIL import Image

from habitus.config import Config
from habitus.db import Row, connect
from habitus.records import put_item, select
from habitus.render import ComfyUI, enqueue, portrait, run_next, workflow
from habitus.snapshot import read, recompute


def square() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (512, 512), "tan").save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def job(cfg: Config) -> Row:
    with connect(cfg, write=True) as db:
        put_item(
            db,
            cfg,
            {"name": "Collar shirt", "category": "shirt", "fibre": "Cotton", "colours": ["Ivory"]},
        )
        select(db, cfg, {"items": ["collar-shirt"], "name": "Work"}, save=True)
        enqueue(db, cfg, 1)
        enqueue(db, cfg, "all")
    data = recompute(cfg)
    assert len(data["renders"]) == 1
    return data["renders"][0]


def test_graph_and_seed(cfg: Config, job: Row) -> None:
    graph = workflow(cfg, job)
    assert graph["5"]["inputs"]["seed"] == cfg.base_seed + 7919
    assert "face" in graph["3"]["inputs"]["text"]
    for phrase in (
        "Ivory Collar shirt Cotton",
        "minimalist lobby",
        "headless tailor's mannequin",
        "35mm",
    ):
        assert phrase in graph["2"]["inputs"]["text"]
    assert graph["1"]["inputs"]["ckpt_name"] == cfg.checkpoint
    assert job["status"] == "queued"


def test_mocked_comfy_end_to_end(cfg: Config, job: Row) -> None:
    requests = []

    def handle(req: httpx.Request) -> httpx.Response:
        assert req.url.host == "127.0.0.1"
        requests.append(req.url.path)
        if req.url.path == "/prompt":
            assert read(cfg)["renders"][0]["status"] == "rendering"
            assert json.loads(req.content)["prompt"] == workflow(cfg, job)
            return httpx.Response(200, json={"prompt_id": "abc"})
        if req.url.path == "/history/abc":
            if len(requests) == 2:
                return httpx.Response(200, json={})
            output = {"7": {"images": [{"filename": "one.png", "subfolder": "", "type": "output"}]}}
            return httpx.Response(200, json={"abc": {"outputs": output}})
        assert req.url.params["filename"] == "one.png"
        return httpx.Response(200, content=square())

    client = httpx.Client
    with (
        patch(
            "habitus.render.httpx.Client",
            side_effect=lambda **kw: client(transport=httpx.MockTransport(handle), **kw),
        ),
        patch("habitus.render.time.sleep"),
    ):
        assert run_next(cfg, ComfyUI(cfg))
    assert requests == ["/prompt", "/history/abc", "/history/abc", "/view"]
    assert not run_next(cfg)
    assert read(cfg)["renders"][0]["status"] == "done"
    assert (cfg.data / "egress.log").read_text() == ""
    assert "/prompt" in (cfg.data / "render.log").read_text()
    assert (cfg.renders / "outfit-1.original.png").read_bytes() == square()
    with Image.open(cfg.renders / "outfit-1.png") as image:
        assert image.size == (832, 1216)


def test_failure_restart_and_retry(cfg: Config, job: Row) -> None:
    class Broken:
        def generate(self, job: Row) -> bytes:
            raise httpx.ConnectError("offline")

    with connect(cfg, write=True) as db:
        db.execute("UPDATE render_jobs SET status='rendering'")
    assert run_next(cfg, Broken())
    failed = read(cfg)["renders"][0]
    assert failed["status"] == "failed" and "offline" in failed["error"]
    with connect(cfg, write=True) as db:
        enqueue(db, cfg, 1)
    assert recompute(cfg)["renders"][0]["seed"] == job["seed"]


def test_crop_fallback(cfg: Config) -> None:
    with patch("habitus.render.ImageOps.fit", side_effect=ValueError("crop")):
        portrait(cfg, 1, square())
    assert (cfg.renders / "outfit-1.png").read_bytes() == square()


def test_black_frame_fails_without_overwriting_previous_image(cfg: Config, job: Row) -> None:
    portrait(cfg, 1, square())
    path = cfg.renders / "outfit-1.png"
    previous = path.read_bytes()

    class BlackFrame:
        def generate(self, job: Row) -> bytes:
            buf = io.BytesIO()
            Image.new("RGB", (512, 512), "black").save(buf, "PNG")
            return buf.getvalue()

    assert run_next(cfg, BlackFrame())
    failed = read(cfg)["renders"][0]
    assert failed["status"] == "failed" and "black frame" in failed["error"]
    assert path.read_bytes() == previous
