"""Durable photo drafts. Only explicit acceptance creates a wardrobe item."""

import colorsys
import fcntl
import hashlib
import json
import logging
import re
from pathlib import Path
from typing import get_args

from PIL import Image, ImageStat
from pydantic import Field

from .config import Config
from .db import DB, Row, atomic, connect, find, insert, rows, update
from .ingest import decode_photo, encode_photo
from .records import Category, Name, Record, put_item, validate_register
from .vision import LocalVision

LABELS = {"bottom": "trousers", "knit": "jumper", "outerwear": "coat"}
HINTS = {
    "shoes": "shoes boots trainers sneakers loafers heels sandals slippers derbies brogues",
    "bottom": "trousers shorts jeans chinos skirt joggers leggings pants",
    "suit": "suit tuxedo",
    "outerwear": "coat overcoat trench parka raincoat mac",
    "jacket": "jacket blazer overshirt",
    "knit": "jumper sweater cardigan knit pullover hoodie sweatshirt rollneck turtleneck",
    "shirt": "shirt tee polo blouse top tshirt",
    "accessory": "scarf gloves belt tie bag hat cap watch",
}


class Changes(Record):
    name: str | None = Field(default=None, max_length=180)
    category: Category | None = None
    context: Name | None = Field(default=None, alias="register")
    colours: list[Name] = Field(default_factory=list, max_length=24)
    brand: str | None = Field(default=None, max_length=180)
    fibre: str | None = Field(default=None, max_length=180)


def colour(im: Image.Image) -> str:
    """Estimate from the centre, so a plain studio backdrop has less influence."""
    w, h = im.size
    sample = im.crop((w // 3, h // 3, max(w // 3 + 1, 2 * w // 3), max(h // 3 + 1, 2 * h // 3)))
    hue, sat, val = colorsys.rgb_to_hsv(*(v / 255 for v in ImageStat.Stat(sample).median))
    hue *= 360
    if val < 0.14:
        return "Black"
    if sat < 0.12:
        return (
            "Charcoal"
            if val < 0.3
            else "Grey"
            if val < 0.73
            else "Off-white"
            if val < 0.92
            else "White"
        )
    if hue < 15 or hue >= 340:
        return "Oxblood" if val < 0.57 else "Red"
    if hue < 57:
        if val < 0.56:
            return "Brown"
        return "Camel" if sat > 0.4 else "Beige" if val < 0.9 else "Ivory"
    if hue < 175:
        return "Olive" if hue < 95 else "Green"
    if hue < 260:
        return "Navy" if val < 0.52 else "Blue"
    return "Purple" if hue < 310 else "Pink"


def hints(filename: str, im: Image.Image) -> Row:
    words = set(re.findall("[a-z]+", Path(filename).stem.lower()))
    category = next((k for k, terms in HINTS.items() if words.intersection(terms.split())), None)
    return {"category": category, "colours": [colour(im)]}


def normalise_suggestions(value: Row) -> Row:
    # All model output is untrusted. Never infer commercial or care data.
    category = value.get("category")
    if category not in get_args(Category):
        return {}
    result: Row = {"category": category}
    for key in ("name", "colour"):
        text = value.get(key)
        if isinstance(text, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z '–-]{1,50}", text.strip()):
            text = text.strip().lower()
            if text in ("none", "unknown", "null", "unclear"):
                continue
            if key == "name":
                result["subcategory"] = text
            else:
                result["colours"] = [text.capitalize()]
    return result


def present(config: Config, draft: Row) -> Row:
    if not config.vision_model and draft["status"] in ("queued", "analysing"):
        draft = {**draft, "status": "manual"}
    fields = json.loads(draft["suggestions"])
    edits = json.loads(draft["edits"])
    if fields.get("category") != edits.get("category", fields.get("category")):
        fields.pop("subcategory", None)
    fields.update(edits)
    fields.setdefault("register", next(iter(config.registers)))
    category = fields.get("category")
    suggestion = fields.get("subcategory") or LABELS.get(category, category)
    if not fields.get("name"):
        fields["name"] = (
            " ".join([*fields["colours"][:1], suggestion]).capitalize()[:180] if suggestion else ""
        )
    return (
        {k: draft[k] for k in ("id", "filename", "photo", "status", "created_at")}
        | fields
        | {"custom_name": bool(edits.get("name"))}
    )


def listing(db: DB, config: Config) -> list[Row]:
    return [present(config, d) for d in rows(db, "SELECT * FROM photo_drafts ORDER BY id")]


def duplicate(db: DB, key: str) -> Row | None:
    item = db.execute("SELECT slug,name FROM items WHERE photo=?", (key,)).fetchone()
    if item:
        return {"duplicate": "wardrobe", **dict(item)}
    draft = db.execute("SELECT id FROM photo_drafts WHERE photo=?", (key,)).fetchone()
    return {"duplicate": "inbox", "id": draft["id"]} if draft else None


def stage(config: Config, raw: bytes, filename: str) -> Row:
    key = hashlib.sha256(raw).hexdigest() + ".jpg"
    with connect(config) as db:
        if existing := duplicate(db, key):
            return existing
    filename = Path(filename.replace("\\", "/")).name[:180] or "Photo"
    original = decode_photo(raw)
    suggestions = hints(filename, original)
    images = encode_photo(original)
    with connect(config, write=True) as db:
        if existing := duplicate(db, key):
            return existing
        for folder, data in images.items():
            atomic(config.data / "inbox" / folder / key, data)
        ident = insert(
            db,
            "photo_drafts",
            {
                "photo": key,
                "filename": filename,
                "suggestions": json.dumps(suggestions),
                "status": "queued" if config.vision_model else "manual",
                "created_at": config.now().isoformat(),
            },
        )
    return {"id": ident}


def selected(db: DB, ids: list[int]) -> list[Row]:
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("Select one or more distinct photos")
    return [find(db, "photo_drafts", i) for i in ids]


def change(config: Config, ids: list[int], fields: Row) -> list[Row]:
    patch = Changes.model_validate(fields).model_dump(by_alias=True, exclude_unset=True)
    validate_register(config, patch.get("register"))
    with connect(config, write=True) as db:
        result = []
        for d in selected(db, ids):
            edits = json.loads(d["edits"]) | patch
            if not edits.get("register"):
                edits.pop("register", None)
            d["edits"] = json.dumps(edits)
            update(db, "photo_drafts", d["id"], {"edits": d["edits"]})
            result.append(present(config, d))
        return result


def finish(config: Config, ids: list[int], *, accept: bool) -> list[str]:
    """Commit all selected garments or none. Never upsert over a real piece."""
    slugs = []
    with connect(config, write=True) as db:
        drafts = [present(config, d) for d in selected(db, ids)]
        if accept:
            for d in drafts:
                if not d.get("category"):
                    raise ValueError(f"Choose a category for {d['filename']}")
                if db.execute("SELECT 1 FROM items WHERE photo=?", (d["photo"],)).fetchone():
                    raise ValueError(f"{d['filename']} is already in the wardrobe")
            for d in drafts:
                for folder in ("photos", "thumbs"):
                    target = config.data / folder / d["photo"]
                    atomic(target, (config.data / "inbox" / folder / d["photo"]).read_bytes())
                item = {k: d[k] for k in (*Changes.columns(), "subcategory", "photo") if k in d}
                slugs.append(put_item(db, config, item))
        db.executemany("DELETE FROM photo_drafts WHERE id=?", [(i,) for i in ids])
    # A new upload of the same bytes may have arrived after the commit.
    with connect(config, write=True) as db:
        for d in drafts:
            if not db.execute("SELECT 1 FROM photo_drafts WHERE photo=?", (d["photo"],)).fetchone():
                for folder in ("photos", "thumbs"):
                    (config.data / "inbox" / folder / d["photo"]).unlink(missing_ok=True)
    return slugs


def retry(config: Config, ids: list[int]) -> None:
    if not config.vision_model:
        raise ValueError("No local vision model configured")
    with connect(config, write=True) as db:
        for d in selected(db, ids):
            update(db, "photo_drafts", d["id"], {"status": "queued"})


def analyse_next(config: Config, model: LocalVision) -> bool:
    from .snapshot import refresh_inbox

    with (config.data / "vision.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        with connect(config) as db:
            queue = rows(
                db,
                "SELECT * FROM photo_drafts WHERE status IN ('queued','analysing') ORDER BY id LIMIT 1",
            )
        if not queue:
            model.release_if_idle()
            return False
        draft = queue[0]
        ident = draft["id"]
        with connect(config, write=True) as db:
            update(db, "photo_drafts", ident, {"status": "analysing"})
        refresh_inbox(config)
        try:
            path = config.data / "inbox" / "thumbs" / draft["photo"]
            info = normalise_suggestions(model.describe(path))
            # If Vision cannot identify a single garment, require a human category.
            suggestions = json.loads(draft["suggestions"]) | (info or {"category": None})
            values = {"status": "ready", "suggestions": json.dumps(suggestions)}
        except (OSError, ValueError, RuntimeError, TypeError) as exc:
            logging.getLogger(__name__).warning(
                "Local analysis failed for draft %d (%s)", ident, type(exc).__name__
            )
            values = {"status": "failed"}
        with connect(config, write=True) as db:
            # Manual changes live in a separate column, even if edited during inference.
            db.execute(
                """UPDATE photo_drafts SET status=?,suggestions=?
                WHERE id=? AND status='analysing'""",
                (values["status"], values.get("suggestions", draft["suggestions"]), ident),
            )
        refresh_inbox(config)
        return True
