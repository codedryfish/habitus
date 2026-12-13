"""One reminder per trigger. Finished and cancelled triggers stay in the ledger."""

from datetime import date, timedelta

from .db import DB, Row, rows


def schedule(db: DB, items: list[Row]) -> None:
    for i in items:
        if i["state"] == "retired":
            continue
        ident = i["id"]
        material = i["care_class"]
        last = i["last_wear"]

        def remind(kind: str, detail: str, due: str, trigger: str, ident: int = ident) -> None:
            db.execute(
                """INSERT INTO care_events(item_id,kind,due_date,detail,rule_key)
                VALUES(?,?,?,?,?) ON CONFLICT(rule_key) DO NOTHING""",
                (ident, kind, due, detail, f"{ident}-{trigger}"),
            )

        def previous(kind: str, ident: int = ident) -> str | None:
            return db.execute(
                """SELECT MAX(COALESCE(done_date,substr(cancelled_at,1,10)))
                FROM care_events WHERE item_id=? AND kind=?""",
                (ident, kind),
            ).fetchone()[0]

        if material == "leather":
            start = previous("condition") or i["purchased"] or i["created_at"][:10]
            due = date.fromisoformat(start) + timedelta(days=90)
            remind(
                "condition",
                "Condition leather every three months.",
                due.isoformat(),
                f"leather-{start}",
            )
        if not last:
            continue
        coat = material == "wool" and i["category"] == "outerwear"
        if coat:
            remind("air", "Air on a broad hanger for 24 hours.", last, f"air-{last}")
            if i["state"] == "off-season" and (previous("clean") or "") < last:
                remind(
                    "clean",
                    "Clean before off-season storage.",
                    i["updated_at"][:10],
                    f"store-{last}",
                )
        elif material in ("wool", "cashmere", "cotton", "blend", "synthetic", "silk"):
            limit = {"wool": 6, "cashmere": 5, "cotton": 3, "blend": 4, "synthetic": 3, "silk": 2}[
                material
            ]
            anchor = previous("clean") or ""
            trigger = db.execute(
                """SELECT day FROM wear_log WHERE item_id=? AND day>?
                ORDER BY day LIMIT 1 OFFSET ?""",
                (ident, anchor, limit - 1),
            ).fetchone()
            if trigger:
                remind(
                    "clean",
                    f"{limit} wears · clean according to the care label.",
                    trigger[0],
                    f"wash-{anchor}",
                )
        elif material == "leather":
            remind("inspect", "Wipe leather after wear with a soft cloth.", last, f"wipe-{last}")
        elif material == "suede":
            remind(
                "inspect", "Brush dry suede and protect. Never use water.", last, f"brush-{last}"
            )


def agenda(db: DB, today: date) -> dict[str, list[Row]]:
    groups: dict[str, list[Row]] = {
        k: [] for k in ("overdue", "today", "upcoming", "undated", "completed", "cancelled")
    }
    for event in rows(
        db,
        """SELECT c.*,i.slug AS item,i.name FROM care_events c
            JOIN items i ON i.id=c.item_id WHERE i.state!='retired' ORDER BY due_date,c.id""",
    ):
        due = event["due_date"]
        delta = (date.fromisoformat(due) - today).days if due else None
        event["days"] = delta
        if event["cancelled_at"]:
            group = "cancelled"
        elif event["done_date"]:
            group = "completed"
        elif delta is None:
            group = "undated"
        else:
            group = "today" if delta == 0 else "upcoming" if delta > 0 else "overdue"
        groups[group].append(event)
    return groups
