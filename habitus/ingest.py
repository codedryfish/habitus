"""A dry run and a commit share exactly the same normalisation and validation."""

import csv
import hashlib
import io
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageOps
from pydantic import ValidationError

from .config import Config
from .db import DB, Row, atomic
from .records import Garment, explain, garment, put_item, slugify

MAX_PHOTO = 12 * 1024 * 1024
MAX_TEXT = 4 * 1024 * 1024
ALIASES = {
    "id": "slug",
    "identifier": "slug",
    "item": "name",
    "item_name": "name",
    "garment": "name",
    "type": "category",
    "sub_category": "subcategory",
    "color": "colours",
    "colour": "colours",
    "colors": "colours",
    "primary_colour": "colours",
    "fabric": "fibre",
    "fiber": "fibre",
    "material": "fibre",
    "care": "care_class",
    "care_type": "care_class",
    "cost": "price",
    "purchase_price": "price",
    "purchase_date": "purchased",
    "date_purchased": "purchased",
    "context": "register",
    "image": "photo",
    "note": "notes",
    "designer": "brand",
}


def _convert_heic(raw: bytes) -> bytes:
    if sys.platform != "darwin":
        raise ValueError("Choose a JPEG, PNG or WebP. HEIC import requires macOS.")
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "photo.heic"
        destination = Path(folder) / "photo.jpg"
        source.write_bytes(raw)
        try:
            subprocess.run(
                [
                    "/usr/bin/sips",
                    "-Z",
                    "2200",
                    "-s",
                    "format",
                    "jpeg",
                    str(source),
                    "--out",
                    str(destination),
                ],
                check=True,
                capture_output=True,
                timeout=20,
            )
            return destination.read_bytes()
        except (subprocess.SubprocessError, OSError) as exc:
            raise ValueError("Could not read HEIC. Try a JPEG export.") from exc


def decode_photo(raw: bytes) -> Image.Image:
    if not raw or len(raw) > MAX_PHOTO:
        raise ValueError("Choose a photo up to 12 MiB")
    if raw[4:8] == b"ftyp" and raw[8:12] in (b"heic", b"heix", b"mif1", b"hevc"):
        raw = _convert_heic(raw)
    try:
        with Image.open(io.BytesIO(raw), formats=["PNG", "JPEG", "WEBP"]) as im:
            if im.width * im.height > 36_000_000:
                raise ValueError("Maximum photo resolution is 36 megapixels")
            return ImageOps.exif_transpose(im).convert("RGB")
    except (OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise ValueError("Choose a valid JPEG, PNG or WebP photo") from exc


def encode_photo(original: Image.Image) -> dict[str, bytes]:
    images = {}
    for folder, size in (("photos", 2200), ("thumbs", 520)):
        original.thumbnail((size, size), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        original.save(out, "JPEG", quality=90, exif=b"")
        images[folder] = out.getvalue()
    return images


def photo(config: Config, raw: bytes, *, preview: bool = False) -> str:
    key = hashlib.sha256(raw).hexdigest() + ".jpg"
    original = decode_photo(raw)
    if not preview:
        for folder, content in encode_photo(original).items():
            atomic(config.data / folder / key, content)
    return key


def canonical(name: str) -> str:
    key = re.sub("[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    return ALIASES.get(key, key)


def parse(text: str, fmt: str) -> list[Row]:
    if len(text.encode()) > MAX_TEXT:
        raise ValueError("Import limited to 4 MiB")
    text = text.lstrip("\ufeff")
    if fmt == "json":
        data = json.loads(text)
        records = data if isinstance(data, list) else [data]
    elif fmt == "csv":
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        headers = next(reader, [])
        records = [
            dict(zip(headers, line, strict=True))
            if len(line) == len(headers)
            else {"__error": "Column count differs from the header"}
            for line in reader
            if line
        ]
        if len(headers) != len(set(headers)):
            raise ValueError("Duplicate CSV headers")
    else:
        raise ValueError("Expected csv or json")
    if not 1 <= len(records) <= 5000:
        raise ValueError("Supply 1 to 5000 rows")
    return records


def normalise(row: Row) -> Row:
    if not isinstance(row, dict):
        raise TypeError("Expected a JSON object")
    if "__error" in row:
        raise ValueError(str(row["__error"]))
    data: Row = {}
    for name, value in row.items():
        key = canonical(name)
        if key not in Garment.columns():
            raise ValueError(f"Unknown column: {name}")
        if key in data:
            raise ValueError(f"Duplicate column: {key}")
        if isinstance(value, str):
            value = value.strip()
            if not value:
                continue
            if key in ("category", "condition", "state", "care_class", "location"):
                value = value.lower()
            if key == "currency":
                value = value.upper()
        data[key] = value
    data.setdefault("slug", slugify(str(data.get("name", ""))))
    if not isinstance(data["slug"], str) or not data["slug"]:
        raise ValueError("Supply a slug or name")
    return data


def ingest(
    db: DB,
    config: Config,
    text: str,
    fmt: str,
    *,
    commit: bool = False,
    local_dir: Path | None = None,
) -> Row:
    results = []
    seen = set()
    files: dict[str, Path] = {}
    for n, row in enumerate(parse(text, fmt), 1):
        result: Row = {"row": n, "data": row, "error": None}
        try:
            data = normalise(row)
            result["data"] = data
            slug = data["slug"]
            if slug in seen:
                raise ValueError(f"Duplicate slug: {slug}")
            seen.add(slug)
            key = None
            if (
                local_dir
                and isinstance(data.get("photo"), str)
                and not re.fullmatch(r"[0-9a-f]{64}\.jpg", data["photo"])
            ):
                path = (local_dir / data["photo"]).resolve()
                if not path.is_relative_to(local_dir.resolve()):
                    raise ValueError("Keep imports and photos in the same directory tree")
                if not path.is_file():
                    raise ValueError("Photo must be a regular file")
                with path.open("rb") as f:
                    key = photo(config, f.read(MAX_PHOTO + 1), preview=True)
                files[key] = path
                data["photo"] = None
            old = db.execute("SELECT * FROM items WHERE slug=?", (slug,)).fetchone()
            result["action"] = "update" if old else "create"
            result["data"] = garment(config, data, dict(old) if old else None)
            if key:
                result["data"]["photo"] = key
        except ValidationError as exc:
            result["error"] = explain(exc)
        except (ValueError, TypeError, OSError) as exc:
            result["error"] = str(exc)
        results.append(result)
    valid = not any(r["error"] for r in results)
    if commit and valid:
        for expected, path in files.items():
            with path.open("rb") as f:
                if photo(config, f.read(MAX_PHOTO + 1)) != expected:
                    raise ValueError("Photo changed during import")
        for result in results:
            item = result["data"]
            put_item(db, config, item, item["slug"] if result["action"] == "update" else None)
    return {"rows": results, "valid": valid, "committed": valid and commit}
