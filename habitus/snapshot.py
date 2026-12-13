"""One transaction for all derived data, one atomic publication for readers."""

import fcntl
import json
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import get_args

from . import care, inbox, weather
from .config import Config
from .db import DB, Row, connect, publish, rows
from .proposals import propose
from .records import Category, Garment, heal


def inventory(db: DB, config: Config, today: date) -> list[Row]:
    items = rows(
        db,
        """SELECT i.*,COUNT(w.id) wears,MAX(w.day) last_wear,
            SUM(CASE WHEN w.day>=? THEN 1 ELSE 0 END) recent_wears
            FROM items i LEFT JOIN wear_log w ON w.item_id=i.id
            GROUP BY i.id ORDER BY i.name COLLATE NOCASE,i.slug""",
        (today - timedelta(days=29)).isoformat(),
    )
    for i in items:
        i["colours"] = json.loads(i["colours"])
        days = (today - date.fromisoformat(i["last_wear"])).days if i["last_wear"] else None
        required = config.rotation.get(i["category"], 1)
        i.update(
            rest_days=days,
            rest_required=required,
            rest_left=max(0, required - days) if days is not None else 0,
            cpw=round(i["price"] / i["wears"], 2)
            if i["price"] is not None and i["wears"]
            else None,
        )
    return items


def stats(db: DB, items: list[Row], today: date) -> Row:
    totals: dict[str, float] = defaultdict(float)
    for item in items:
        if item["price"] is not None:
            totals[item["currency"]] += item["price"]
    dates = [(today - timedelta(days=n)).isoformat() for n in reversed(range(14))]
    counts = dict(
        db.execute("SELECT day,count(*) FROM wear_log WHERE day>=? GROUP BY day", (dates[0],))
    )
    return {
        "count": len(items),
        "value": {k: round(v, 2) for k, v in totals.items()},
        "counts": {
            field: dict(Counter(i[field] for i in items).most_common())
            for field in ("category", "register", "state")
        },
        "palette": dict(
            Counter(
                i["colours"][0].casefold() if i["colours"] else "unknown" for i in items
            ).most_common()
        ),
        "cadence": [{"day": d, "wears": counts.get(d, 0)} for d in dates],
        "cost_per_wear": [
            i["slug"] for i in sorted(items, key=lambda i: i["cpw"] or 0) if i["cpw"] is not None
        ],
        "most_worn": [
            i["slug"] for i in sorted(items, key=lambda i: -i["recent_wears"]) if i["recent_wears"]
        ],
        "needs_data": [
            i["slug"] for i in items if not i["photo"] and (not i["fibre"] or not i["colours"])
        ],
    }


def looks(db: DB) -> list[Row]:
    outfits = rows(db, "SELECT * FROM outfits ORDER BY id DESC")
    for look in outfits:
        look["items"] = [
            r[0]
            for r in db.execute(
                """SELECT i.slug FROM outfit_items oi
            JOIN items i ON oi.item_id=i.id WHERE oi.outfit_id=? ORDER BY position""",
                (look["id"],),
            )
        ]
    return outfits


def inbox_state(db: DB, config: Config) -> Row:
    return {
        "photos": inbox.listing(db, config),
        "vision": bool(config.vision_model),
        "heic": sys.platform == "darwin",
        "revision": config.now().isoformat(),
    }


def refresh_inbox(config: Config) -> Row:
    """Publish draft-only changes without making a forecast request for every photo."""
    path = config.data / "snapshot.json"
    if not path.exists():
        return recompute(config)["inbox"]
    with (config.data / "snapshot.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        snapshot = json.loads(path.read_text())
        with connect(config) as db:
            snapshot["inbox"] = inbox_state(db, config)
        publish(path, snapshot)
        return snapshot["inbox"]


def recompute(config: Config) -> Row:
    # Serialise CLI and service publishers, but never hold SQLite over HTTP.
    with (config.data / "snapshot.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        forecast = weather.forecast(config)
        now = config.now()
        today = now.date()
        with connect(config, write=True) as db:
            heal(db, config)
            items = inventory(db, config, today)
            care.schedule(db, items)
            shopping = rows(db, "SELECT * FROM shopping ORDER BY id DESC")
            for entry in shopping:
                checked = entry["price_asof"]
                entry["age"] = (today - date.fromisoformat(checked)).days if checked else None
            proposals = [
                propose(config, items, reg, next(iter(forecast["days"]), None))
                for reg in config.registers
            ]
            db.execute("DELETE FROM gaps")
            gaps = [g for p in proposals for g in p["gaps"]]
            for g in gaps:
                db.execute("INSERT INTO gaps VALUES(:register,:category,:detail)", g)
                categories = {
                    "knit": {"knit", "shirt"},
                    "shirt": {"shirt", "knit"},
                    "bottom": {"bottom", "suit"},
                    "outerwear": {"outerwear", "jacket"},
                }
                g["shopping"] = [
                    s["id"]
                    for s in shopping
                    if s["status"] in ("pending", "approved")
                    and s["category"] in categories.get(g["category"], {g["category"]})
                    and s["register"] in (None, g["register"])
                ]
            jobs = rows(db, "SELECT * FROM render_jobs ORDER BY outfit_id")
            snapshot = {
                "updated_at": now.isoformat(),
                "today": today.isoformat(),
                "timezone": config.timezone,
                "registers": config.registers,
                "currency": config.currency,
                "collection": config.collection,
                "categories": list(get_args(Category)),
                "fields": Garment.model_json_schema()["properties"],
                "items": items,
                "inbox": inbox_state(db, config),
                "weather": forecast,
                "proposals": proposals,
                "gaps": gaps,
                "outfits": looks(db),
                "renders": jobs,
                "care": care.agenda(db, today),
                "shopping": shopping,
                "stats": stats(db, items, today),
                "wear_log": rows(
                    db,
                    """SELECT i.slug AS item,w.day,w.register,w.weather,w.note FROM wear_log w
                            JOIN items i ON i.id=w.item_id ORDER BY day DESC,w.id DESC LIMIT 100""",
                ),
            }
        publish(config.data / "renders.json", jobs)
        publish(config.data / "snapshot.json", snapshot)
        return snapshot


def read(config: Config) -> Row:
    try:
        snapshot = json.loads((config.data / "snapshot.json").read_text())
        return snapshot if "inbox" in snapshot else recompute(config)
    except (FileNotFoundError, json.JSONDecodeError):
        return recompute(config)
