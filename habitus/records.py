"""Validated writes shared by the ASGI service, imports and CLI."""

import json
import re
from datetime import date, timedelta
from typing import Annotated, Literal
from unicodedata import normalize
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .config import Config
from .db import DB, Row, find, insert, update

Category = Literal["suit", "shirt", "knit", "bottom", "outerwear", "jacket", "shoes", "accessory"]
CareClass = Literal["wool", "cashmere", "silk", "leather", "suede", "cotton", "synthetic", "blend"]
Name = Annotated[str, Field(min_length=1, max_length=180)]
Price = Annotated[float, Field(ge=0, le=1_000_000_000, allow_inf_nan=False)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_max_length=4000)

    @classmethod
    def columns(cls) -> set[str]:
        return {field.alias or key for key, field in cls.model_fields.items()}

    @field_validator(
        "purchased", "price_asof", "due_date", "done_date", "day", mode="before", check_fields=False
    )
    @classmethod
    def iso(cls, value: object) -> object:
        if value is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value)):
            raise ValueError("Use YYYY-MM-DD")
        return value


class Garment(Record):
    slug: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=120)
    category: Category
    name: Name
    subcategory: str | None = None
    brand: str | None = None
    model: str | None = None
    colours: list[Name] = Field(default_factory=list, max_length=24)
    fibre: str | None = None
    care_class: CareClass | None = None
    fit: str | None = None
    size: str | None = None
    condition: Literal["new", "good", "worn", "repair"] = "good"
    location: Literal["home", "offsite", "in-transit", "storage"] = "home"
    state: Literal["in-wardrobe", "worn", "in-laundry", "off-season", "retired"] = "in-wardrobe"
    context: Name = Field(alias="register")
    price: Price | None = None
    currency: str = Field(pattern="^[A-Z]{3}$")
    purchased: date | None = None
    photo: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}\.jpg$")
    notes: str | None = None

    @field_validator("colours", mode="before")
    @classmethod
    def colour_list(cls, value: object) -> object:
        if isinstance(value, str):
            if value.strip().startswith("["):
                return json.loads(value)
            return [v.strip() for v in re.split("[,|;]", value) if v.strip()]
        return value


class Event(Record):
    item_id: int
    kind: Literal["clean", "condition", "store", "air", "inspect"]
    due_date: date | None = None
    detail: str | None = None
    done_date: date | None = None


class Purchase(Record):
    item: Name
    brand: str | None = None
    url: str | None = None
    price: Price | None = None
    status: Literal["pending", "approved", "bought", "dropped"] = "pending"
    note: str | None = None
    price_asof: date | None = None
    category: Category | None = None
    context: Name | None = Field(default=None, alias="register")

    @field_validator("url")
    @classmethod
    def website(cls, url: str | None) -> str | None:
        if url:
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                raise ValueError("Expected a website URL")
        return url


class Selection(Record):
    items: list[Name] = Field(min_length=1, max_length=60)
    context: Name | None = Field(default=None, alias="register")
    day: date | None = None
    weather: str | None = None
    note: str | None = None
    name: Name | None = None


def explain(exc: ValidationError) -> str:
    return " · ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())


def slugify(name: str) -> str:
    ascii_name = normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub("[^a-z0-9]+", "-", ascii_name.lower())[:110].strip("-")


def validate_register(config: Config, value: str | None) -> None:
    if value is not None and value not in config.registers:
        raise ValueError(f"Unknown register: {value}")


def garment(config: Config, fields: Row, old: Row | None = None) -> Row:
    data = {k: v for k, v in (old or {}).items() if k in Garment.columns()}
    data.update(fields)
    data.setdefault("slug", slugify(str(data.get("name", ""))))
    data.setdefault("currency", config.currency)
    data.setdefault("register", next(iter(config.registers)))
    item = Garment.model_validate(data).model_dump(mode="json", by_alias=True)
    validate_register(config, item["register"])
    if item["photo"] and not (config.data / "photos" / item["photo"]).is_file():
        raise ValueError("Photo must be uploaded first")
    return item


def put_item(db: DB, config: Config, fields: Row, slug: str | None = None) -> str:
    old = find(db, "items", slug) if slug else None
    item = garment(config, fields, old)
    item["colours"] = json.dumps(item["colours"])
    if old and all(old[k] == v for k, v in item.items()):
        return item["slug"]
    item["updated_at"] = config.now().isoformat()
    if old:
        update(db, "items", old["id"], item)
    else:
        if not fields.get("slug"):
            base = item["slug"]
            n = 1
            while db.execute("SELECT 1 FROM items WHERE slug=?", (item["slug"],)).fetchone():
                n += 1
                item["slug"] = f"{base}-{n}"
        insert(db, "items", {**item, "created_at": item["updated_at"]})
    return item["slug"]


def select(db: DB, config: Config, data: Row, *, save: bool = False) -> int:
    pick = Selection.model_validate(data)
    items = [find(db, "items", s) for s in dict.fromkeys(pick.items)]
    reg = pick.context or items[0]["register"]
    validate_register(config, reg)
    if any(i["register"] != reg for i in items):
        raise ValueError("All pieces must belong to this register")
    now = config.now()
    if save:
        if not pick.name:
            raise ValueError("Give the look a name")
        oid = insert(
            db, "outfits", {"name": pick.name, "register": reg, "created_at": now.isoformat()}
        )
        for position, item in enumerate(items):
            insert(
                db, "outfit_items", {"outfit_id": oid, "item_id": item["id"], "position": position}
            )
        return oid
    day = pick.day or now.date()
    if day > now.date():
        raise ValueError("Cannot wear an item in the future")
    for item in items:
        db.execute(
            """INSERT INTO wear_log(item_id,day,register,weather,note) VALUES(?,?,?,?,?)
            ON CONFLICT(item_id,day) DO NOTHING""",
            (item["id"], day.isoformat(), reg, pick.weather, pick.note),
        )
        if day == now.date():
            update(
                db,
                "items",
                item["id"],
                {"state": "worn", "location": "in-transit", "updated_at": now.isoformat()},
            )
    return len(items)


def edit(db: DB, config: Config, table: str, fields: Row, key: int | None = None) -> int:
    model = Event if table == "care_events" else Purchase
    old = find(db, table, key) if key is not None else {}
    data = {k: v for k, v in old.items() if k in model.columns()}
    data.update(fields)
    if table == "care_events":
        if "item" in data:
            data["item_id"] = find(db, "items", data.pop("item"))["id"]
        if old.get("cancelled_at"):
            raise ValueError("This event has been cancelled")
    else:
        if data.get("price") != old.get("price") and "price_asof" not in fields:
            data["price_asof"] = config.now().date() if data.get("price") is not None else None
    values = model.model_validate(data).model_dump(mode="json", by_alias=True)
    validate_register(config, values.get("register"))
    if key is None:
        return insert(db, table, values)
    update(db, table, key, values)
    return key


def remove(db: DB, config: Config, table: str, key: str | int) -> None:
    old = find(db, table, key)
    if table == "care_events":
        update(db, table, old["id"], {"cancelled_at": config.now().isoformat()})
    elif table == "shopping":
        update(db, table, old["id"], {"status": "dropped"})
    else:
        db.execute("DELETE FROM items WHERE id=?", (old["id"],))


def heal(db: DB, config: Config) -> int:
    now = config.now()
    return db.execute(
        """UPDATE items SET state='in-wardrobe',location='home',updated_at=?
      WHERE state='worn' AND (SELECT MAX(day) FROM wear_log WHERE item_id=items.id)<=?""",
        (now.isoformat(), (now.date() - timedelta(days=2)).isoformat()),
    ).rowcount
