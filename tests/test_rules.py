from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

import httpx
import pytest

from habitus.config import Config
from habitus.db import Row, connect, rows
from habitus.proposals import propose
from habitus.records import edit, put_item, remove, select
from habitus.snapshot import recompute
from habitus.weather import URL, forecast


def piece(slug: str, cat: str, rest: int = 4, **kw: object) -> Row:
    return {
        "slug": slug,
        "name": slug,
        "category": cat,
        "condition": "good",
        "register": "work",
        "state": "in-wardrobe",
        "location": "home",
        "rest_days": rest,
        "rest_required": 2,
        "rest_left": max(2 - rest, 0),
        "subcategory": None,
        "care_class": None,
        "fibre": None,
        **kw,
    }


@pytest.mark.parametrize(
    ("temperature", "expected"),
    [
        (9.9, ["long", "mock"]),
        (10, ["mid", "knit"]),
        (14, ["mid", "knit"]),
        (15, ["mid", "shirt"]),
        (18, ["mid", "shirt"]),
        (18.1, ["shirt"]),
    ],
)
def test_temperature_and_one_light_top(
    cfg: Config, temperature: float, expected: list[str]
) -> None:
    pieces = [
        piece("long", "outerwear", subcategory="long"),
        piece("mid", "jacket"),
        piece("knit", "knit", 20),
        piece("mock", "knit", subcategory="mock"),
        piece("shirt", "shirt"),
    ]
    proposal = propose(cfg, pieces, "work", {"tmax": temperature, "rain": 0})
    assert proposal["items"] == expected
    assert proposal == propose(cfg, pieces[::-1], "work", {"tmax": temperature, "rain": 0})


def test_rain_cutoff_and_wool_preference(cfg: Config) -> None:
    pieces = [
        piece("suede", "shoes", 16, fibre="Brushed suede"),
        piece("calf", "shoes", 4),
        piece("cotton", "outerwear", 20),
        piece("wool", "outerwear", 3, care_class="wool"),
    ]
    assert propose(cfg, pieces, "work", {"tmax": 13, "rain": 49})["items"] == ["cotton", "suede"]
    rain = propose(cfg, pieces, "work", {"tmax": 13, "rain": 50})
    assert rain["items"] == ["wool", "calf"]
    assert "no suede" in rain["reason"]


def test_register_and_availability(cfg: Config) -> None:
    options = [
        piece("ok", "shirt"),
        piece("other", "shirt", 24, register="street"),
        piece("repair", "shirt", 22, condition="repair"),
        piece("stored", "shirt", 20, location="storage"),
        piece("dirty", "shirt", 23, state="in-laundry"),
        piece("away", "shirt", 17, state="off-season"),
        piece("retired", "shirt", 18, state="retired"),
    ]
    p = propose(cfg, options, "work", None)
    assert p["items"] == ["ok"] and "no forecast" in p["reason"]
    assert "shopping" in p["reason"] and p["gaps"]


def test_longest_rest_and_forced_reuse(cfg: Config) -> None:
    options = [piece("fresh", "shoes", 1, state="worn", location="in-transit")]
    assert "reuse fresh (rested 1d of 2d)" in propose(cfg, options, "work", None)["reason"]
    options.extend([piece("old", "shoes", 4), piece("older", "shoes", 9)])
    p = propose(cfg, options, "work", None)
    assert p["items"] == ["older"] and "reuse" not in p["reason"]


def test_configurable_rest(cfg: Config) -> None:
    with connect(cfg, write=True) as db:
        for name in ("suit", "shoes", "outerwear"):
            put_item(db, cfg, {"name": name, "category": name})
            select(db, cfg, {"items": [name], "day": "2026-01-13"})
    items = recompute(replace(cfg, rotation={**cfg.rotation, "shoes": 4}))["items"]
    assert {v["slug"]: v["rest_left"] for v in items} == {"suit": 2, "shoes": 3, "outerwear": 1}


def test_gap_links_only_active_relevant_purchases(cfg: Config) -> None:
    with connect(cfg, write=True) as db:
        for reg, status in [
            ("work", "approved"),
            ("social", "pending"),
            ("work", "dropped"),
            (None, "pending"),
        ]:
            edit(
                db,
                cfg,
                "shopping",
                {
                    "item": "Boots",
                    "category": "shoes",
                    "register": reg,
                    "status": status,
                    "price": 54,
                    "price_asof": "2026-01-04",
                },
            )
    data = recompute(cfg)
    gap = next(g for g in data["gaps"] if g["register"] == "work" and g["category"] == "shoes")
    assert set(gap["shopping"]) == {1, 4} and data["shopping"][0]["age"] == 10
    with connect(cfg) as db:
        assert len(rows(db, "SELECT * FROM gaps")) == len(data["gaps"])


def test_care_buckets_completion_cancellation(cfg: Config) -> None:
    with connect(cfg, write=True) as db:
        put_item(db, cfg, {"name": "Item", "category": "knit"})
        for due in ("2026-01-09", "2026-01-14", "2026-01-17", None):
            edit(db, cfg, "care_events", {"item": "item", "kind": "air", "due_date": due})
    groups = recompute(cfg)["care"]
    assert [groups[k][0]["days"] for k in ("overdue", "today", "upcoming", "undated")] == [
        -5,
        0,
        3,
        None,
    ]
    with connect(cfg, write=True) as db:
        edit(db, cfg, "care_events", {"done_date": "2026-01-14"}, 1)
        remove(db, cfg, "care_events", 2)
    groups = recompute(cfg)["care"]
    assert not groups["overdue"] and not groups["today"]
    assert groups["completed"][0]["id"] == 1 and groups["cancelled"][0]["id"] == 2


def test_care_rules_survive_recompute(cfg: Config) -> None:
    with connect(cfg, write=True) as db:
        for garment, material in (
            ("shoes", "leather"),
            ("outerwear", "wool"),
            ("knit", "wool"),
            ("jacket", "suede"),
        ):
            put_item(db, cfg, {"name": garment, "category": garment, "care_class": material})
            select(db, cfg, {"items": [garment]})
        put_item(db, cfg, {"state": "off-season"}, "outerwear")
        for n in range(1, 6):
            select(
                db,
                cfg,
                {"items": ["knit"], "day": (cfg.now().date() - timedelta(days=n)).isoformat()},
            )
    groups = recompute(cfg)["care"]
    assert recompute(cfg)["care"] == groups
    assert groups["upcoming"][0]["days"] == 90
    assert sorted(v["kind"] for v in groups["today"]) == [
        "air",
        "clean",
        "clean",
        "inspect",
        "inspect",
    ]
    assert any("Never use water" in v["detail"] for v in groups["today"])
    with connect(cfg, write=True) as db:
        for task in groups["today"]:
            edit(db, cfg, "care_events", {"done_date": "2026-01-14"}, task["id"])
    assert not recompute(cfg)["care"]["today"]


def test_open_meteo_contract_and_egress(cfg: Config) -> None:
    cfg = replace(cfg, weather_enabled=True)
    daily = {
        "time": ["2026-01-14", "2026-01-15"],
        "temperature_2m_max": [10.1, 13],
        "temperature_2m_min": [2, 3],
        "precipitation_probability_max": [61, 11],
        "weather_code": [61, 2],
    }
    with patch(
        "habitus.weather.httpx.get",
        return_value=httpx.Response(200, json={"daily": daily}, request=httpx.Request("GET", URL)),
    ) as get:
        data = forecast(cfg)
        assert [i["condition"] for i in data["days"]] == ["Rain", "Partly cloudy"]
        assert get.call_args.args == (URL,)
        assert get.call_args.kwargs["params"]["forecast_days"] == 2
        assert get.call_args.kwargs["follow_redirects"] is False
    with patch("habitus.weather.httpx.get", side_effect=httpx.ConnectError("offline")):
        current = recompute(cfg)
        assert current["weather"]["error"] and len(current["proposals"]) == 4
    audit = (cfg.data / "egress.log").read_text().splitlines()
    assert len(audit) == 2 and all(URL in line for line in audit)


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "8.8.8.8", "example.com", "169.254.169.254"])
def test_private_boundary(cfg: Config, host: str) -> None:
    with pytest.raises(ValueError):
        replace(cfg, host=host)
    with pytest.raises(ValueError):
        replace(cfg, comfy_url=f"http://{host}:8189")
