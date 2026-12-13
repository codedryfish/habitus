"""The order of each preference in this file is deliberate and stable."""

from .config import Config
from .db import Row


def is_suede(item: Row) -> bool:
    return any(
        "suede" in str(item.get(k)).lower() for k in ("care_class", "fibre", "name", "subcategory")
    )


def wool(item: Row) -> bool:
    return item["care_class"] in ("wool", "cashmere") or "wool" in str(item["fibre"]).lower()


def propose(config: Config, items: list[Row], register: str, day: Row | None) -> Row:
    high = day["tmax"] if day else None
    rain = day["rain"] if day else 0
    wet = rain >= 50
    cold = high is not None and high < 10
    warm = high is not None and high > 18
    indoor = register == "home"
    reasons = []
    pieces = []
    gaps = []
    pool = [
        i
        for i in items
        if i["register"] == register
        and i["condition"] != "repair"
        and (
            (i["state"] == "in-wardrobe" and i["location"] == "home")
            or (i["state"] == "worn" and i["location"] in ("home", "in-transit"))
        )
        and not (wet and is_suede(i))
    ]

    def choose(
        categories: tuple[str, ...], need: str, preferred: str = "", optional: bool = False
    ) -> None:
        def rank(i: Row) -> tuple:
            rests = i["rest_days"]
            return (
                bool(i["rest_left"]),
                i["state"] == "worn",
                wet and need.endswith("coat") and not wool(i),
                bool(preferred) and i["category"] != preferred,
                cold and i["category"] == "knit" and "mock" not in (i["subcategory"] or "").lower(),
                -(rests if rests is not None else 10**8),
                i["slug"],
            )

        matches = [i for i in pool if i["category"] in categories]
        if need.endswith("coat"):

            def long_coat(i: Row) -> bool:
                return any(
                    k in (i["subcategory"] or "").lower() for k in ("long", "overcoat", "parka")
                )

            matches = [i for i in matches if long_coat(i) == cold]
        if not matches:
            if not optional:
                gaps.append({"register": register, "category": categories[0], "detail": need})
            return
        picked = min(matches, key=rank)
        if picked["rest_left"] or picked["state"] == "worn":
            if optional:
                return
            rest = picked["rest_days"]
            why = (
                f"rested {rest}d of {picked['rest_required']}d"
                if picked["rest_left"]
                else "still marked worn"
            )
            reasons.append(f"reuse {picked['name']} ({why})")
        pieces.append(picked["slug"])

    if high is None:
        reasons.append("no forecast — neutral layers")
    elif indoor:
        reasons.append(f"{high:g}°C high — indoor layers")
    else:
        band = "long coat" if cold else "standalone top" if warm else "mid coat"
        reasons.append(f"{high:g}°C high — {band}")
    if wet:
        reasons.append(
            f"rain {rain:g}% — no suede" + ("; wool preferred" if not (warm or indoor) else "")
        )
    if not indoor and not warm:
        choose(("outerwear", "jacket"), "long coat" if cold else "mid coat")
    top = "knit" if cold or (high is not None and high < 15) else "shirt"
    choose((top, "knit" if top == "shirt" else "shirt"), "light top", top)
    choose(("bottom", "suit"), "trousers or suit")
    choose(("shoes",), "rain-safe shoes" if wet else "shoes")
    if cold and not indoor:
        choose(("accessory",), "accessory", optional=True)
    if pieces:
        chosen = [i for i in pool if i["slug"] in pieces]
        rests = [i["rest_days"] for i in chosen if i["rest_days"] is not None]
        if not any(i["rest_left"] or i["state"] == "worn" for i in chosen):
            reasons.append(f"rested at least {min(rests)}d" if rests else "unworn rotation")
    if gaps:
        reasons.append("missing " + ", ".join(g["detail"] for g in gaps) + " — see shopping")
    return {"register": register, "items": pieces, "reason": " · ".join(reasons), "gaps": gaps}
