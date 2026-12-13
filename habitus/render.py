"""Durable FIFO, one consumer, replaceable local image backend."""

import fcntl
import io
import json
import logging
import time
from typing import Protocol

import httpx
from PIL import Image, ImageOps

from .config import Config
from .db import DB, Row, atomic, connect, find, rows
from .snapshot import recompute

STYLE = (
    "editorial fashion photograph, dark academia, headless tailor's mannequin, full body, "
    "frame crops above the neck so no face is visible, cinematic film still, 35mm film, "
    "muted desaturated colour grade, fine grain, soft directional light, shallow depth of field, photoreal"
)
NEGATIVE = (
    "face, portrait close-up, cartoon, illustration, watermark, logo, text, bright saturated colours, "
    "flat lighting, white studio background, person, human head, multiple mannequins"
)
SCENES = {
    "work": "minimalist lobby with tall windows and grey morning light",
    "social": "dark members' club salon, aged wood, brass lamp light",
    "street": "wet cobblestone lane and old stone façades at dusk",
    "home": "quiet study, fireplace glow, bookshelves",
}


def prompt(db: DB, oid: int) -> str:
    look = find(db, "outfits", oid)
    pieces = rows(
        db,
        """SELECT i.name,i.colours,i.fibre FROM items i JOIN outfit_items oi
             ON i.id=oi.item_id WHERE oi.outfit_id=? ORDER BY position""",
        oid,
    )
    garments = [
        " ".join(filter(None, [", ".join(json.loads(i["colours"])), i["name"], i["fibre"]]))
        for i in pieces
    ]
    scene = SCENES.get(look["register"], "old atelier, muted window light")
    return f"(single headless dress form:1.3), a headless tailor's mannequin on a wooden stand, centred display of {', '.join(garments)}, on a tailor's dummy, in a {scene}. {STYLE}."


def enqueue(db: DB, config: Config, oid: int | str) -> list[int]:
    ids = (
        [r[0] for r in db.execute("SELECT id FROM outfits ORDER BY id")]
        if oid == "all"
        else [int(oid)]
    )
    for ident in ids:
        stamp = config.now().isoformat()
        db.execute(
            """INSERT INTO render_jobs(outfit_id,status,seed,prompt,created_at,updated_at)
          VALUES(?,'queued',?,?,?,?) ON CONFLICT(outfit_id) DO UPDATE SET status='queued',
          seed=excluded.seed,prompt=excluded.prompt,created_at=excluded.created_at,
          updated_at=excluded.updated_at,error=NULL WHERE status IN ('done','failed')""",
            (ident, config.base_seed + ident * 7919, prompt(db, ident), stamp, stamp),
        )
    return ids


def workflow(config: Config, job: Row) -> Row:
    def node(kind: str, **inputs: object) -> Row:
        return {"class_type": kind, "inputs": inputs}

    loader = (
        node("DiffusersLoader", model_path=config.diffusers_model)
        if config.diffusers_model
        else node("CheckpointLoaderSimple", ckpt_name=config.checkpoint)
    )
    return {
        "1": loader,
        "2": node("CLIPTextEncode", clip=["1", 1], text=job["prompt"]),
        "3": node("CLIPTextEncode", clip=["1", 1], text=NEGATIVE),
        "4": node(
            "EmptyLatentImage", width=config.sample_width, height=config.sample_height, batch_size=1
        ),
        "5": node(
            "KSampler",
            model=["1", 0],
            positive=["2", 0],
            negative=["3", 0],
            latent_image=["4", 0],
            seed=job["seed"],
            steps=config.steps,
            cfg=config.guidance,
            sampler_name="euler_ancestral" if config.diffusers_model else "dpmpp_2m",
            scheduler="normal" if config.diffusers_model else "karras",
            denoise=1,
        ),
        "6": node("VAEDecode", samples=["5", 0], vae=["1", 2]),
        "7": node("SaveImage", images=["6", 0], filename_prefix=f"Habitus-{job['outfit_id']}"),
    }


class Adapter(Protocol):
    def generate(self, job: Row) -> bytes: ...


class ComfyUI:
    def __init__(self, config: Config) -> None:
        self.config = config

    def generate(self, job: Row) -> bytes:
        cfg = self.config

        def audit(request: httpx.Request) -> None:
            # Local IPC is recorded separately from external egress.
            log(cfg, f"{job['outfit_id']} {request.method} {request.url.path}")

        with httpx.Client(
            base_url=cfg.comfy_url,
            timeout=min(cfg.render_timeout, 30),
            trust_env=False,
            follow_redirects=False,
            event_hooks={"request": [audit]},
        ) as client:
            response = client.post("/prompt", json={"prompt": workflow(cfg, job)})
            if response.is_error:
                raise RuntimeError(
                    f"ComfyUI rejected workflow ({response.status_code}): {response.text[:350]}"
                )
            pid = response.raise_for_status().json()["prompt_id"]
            deadline = time.monotonic() + cfg.render_timeout
            while time.monotonic() < deadline:
                result = client.get(f"/history/{pid}").raise_for_status().json().get(pid, {})
                status = result.get("status", {})
                if status.get("status_str") == "error":
                    errors = [
                        v.get("exception_message")
                        for k, v in status.get("messages", [])
                        if k == "execution_error"
                    ]
                    raise RuntimeError(
                        f"ComfyUI execution failed: {errors or 'check the local model'}"
                    )
                images = result.get("outputs", {}).get("7", {}).get("images", [])
                if images:
                    image = images[0]
                    params = {k: image[k] for k in ("filename", "subfolder", "type") if k in image}
                    return client.get("/view", params=params).raise_for_status().content
                if status.get("completed"):
                    raise RuntimeError("ComfyUI returned no image")
                time.sleep(1)
        raise TimeoutError("Timed out waiting for ComfyUI")


def log(config: Config, message: str) -> None:
    with (config.data / "render.log").open("a") as f:
        f.write(f"{config.now().isoformat()} {message}\n")


def portrait(config: Config, oid: int, raw: bytes) -> None:
    path = config.renders / f"outfit-{oid}.png"
    with Image.open(io.BytesIO(raw), formats=["PNG"]) as im:
        im.load()
        if im.convert("RGB").getbbox() is None:
            raise ValueError(
                "ComfyUI returned a black frame. Check the model and GPU precision settings."
            )
        atomic(path.with_suffix(".original.png"), raw)
        try:
            cropped = ImageOps.fit(im, (832, 1216), method=Image.Resampling.LANCZOS)
            out = io.BytesIO()
            cropped.save(out, "PNG")
            data = out.getvalue()
        except (OSError, ValueError, RuntimeError) as exc:
            log(config, f"{oid} crop failed, using original: {exc}")
            data = raw
        atomic(path, data)


def run_next(config: Config, adapter: Adapter | None = None) -> bool:
    """A surviving 'rendering' row under an exclusive lock means a previous worker died."""
    with (config.data / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        with connect(config, write=True) as db:
            queue = rows(
                db,
                """SELECT * FROM render_jobs WHERE status IN ('queued','rendering')
                              ORDER BY created_at,outfit_id LIMIT 1""",
            )
            if not queue:
                return False
            job = queue[0]
            oid = job["outfit_id"]
            db.execute(
                "UPDATE render_jobs SET status='rendering',updated_at=? WHERE outfit_id=?",
                (config.now().isoformat(), oid),
            )
        recompute(config)
        try:
            log(config, f"{oid} rendering seed={job['seed']}")
            portrait(config, oid, (adapter or ComfyUI(config)).generate(job))
            status, error = "done", None
        except Exception as exc:
            logging.getLogger(__name__).exception("Rendering outfit %s", oid)
            status, error = "failed", f"{type(exc).__name__}: {exc}"[:500]
        with connect(config, write=True) as db:
            db.execute(
                "UPDATE render_jobs SET status=?,error=?,updated_at=? WHERE outfit_id=?",
                (status, error, config.now().isoformat(), oid),
            )
        recompute(config)
        log(config, f"{oid} {status} {error or ''}")
        return True
