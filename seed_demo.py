"""Seed only an empty database. All names and wear histories are fictional."""

import csv
from datetime import timedelta
from pathlib import Path

from habitus.config import Config, load
from habitus.db import connect, migrate
from habitus.ingest import photo
from habitus.records import edit, put_item, select
from habitus.snapshot import recompute

# Photo key, register, category, cut, name, house, colour, fibre, care, price, days since wear.
CATALOGUE = """coat,work,outerwear,mid,Chesterfield coat,Arden Row,Camel,Virgin wool,wool,395,9
ivory,work,knit,mock,Merino rollneck,Ellis & Vale,Ivory,Merino wool,wool,115,5
bottom,work,bottom,pleated,Pleated trousers,Arden Row,Charcoal,Wool flannel,wool,175,6
shoes,work,shoes,derby,Cap-toe derbies,Blackmere,Brown,Calf leather,leather,240,7
stone,work,outerwear,long,Stone mac,North Fell,Beige,Cotton twill,cotton,285,3
navysuit,work,suit,two-piece,Two-piece suit,Arden Row,Navy,Worsted wool,wool,640,1
oxford,work,shirt,button-down,Oxford shirt,Cotton House,White,Oxford cotton,cotton,79,1
blackshoe,work,shoes,oxford,Oxford shoes,Blackmere,Black,Calf leather,leather,285,1
scarf,work,accessory,scarf,Fringed scarf,Ellis & Vale,Oxblood,Cashmere,cashmere,110,6
ink,social,outerwear,long,Ink overcoat,Ormond Lane,Navy,Wool,wool,480,14
umber,social,outerwear,mid,Peacoat,North Fell,Brown,Wool melton,wool,295,8
blackroll,social,knit,mock,Fine rollneck,Ellis & Vale,Black,Cashmere,cashmere,185,11
wine,social,shirt,evening,Camp collar shirt,Ormond Lane,Oxblood,Silk,silk,125,3
blackpant,social,bottom,straight,Dinner trousers,Ormond Lane,Black,Wool,wool,160,10
chelsea,social,shoes,boots,Chelsea boots,Blackmere,Brown,Suede,suede,230,15
loafer,social,shoes,loafer,Penny loafers,Blackmere,Oxblood,Leather,leather,205,8
blazer,social,jacket,mid,Herringbone blazer,Arden Row,Charcoal,Tweed,wool,285,5
parka,street,outerwear,long,Field parka,Fallow Works,Olive,Waxed cotton,cotton,270,12
denim,street,jacket,mid,Trucker jacket,Foundry No. 6,Deep blue,Denim,cotton,129,3
stripe,street,shirt,breton,Breton stripe,Marle Studio,Navy,Cotton,cotton,55,4
grey,street,knit,crew,Cable knit,Ellis & Vale,Grey,Lambswool,wool,135,6
jeans,street,bottom,straight,Selvedge jeans,Foundry No. 6,Deep blue,Denim,cotton,155,3
trainer,street,shoes,trainer,Court trainers,Fallow Works,Off-white,Leather,leather,110,2
cap,street,accessory,cap,Flat cap,North Fell,Brown,Tweed,wool,45,13
cardi,home,knit,cardigan,Shawl cardigan,Marle Studio,Beige,Wool,wool,125,9
tee,home,shirt,tee,Jersey tee,Cotton House,White,Organic cotton,cotton,32,2
lounge,home,bottom,joggers,Drawstring joggers,Marle Studio,Grey,Cotton fleece,cotton,65,2
slipper,home,shoes,slipper,House slippers,North Fell,Brown,Suede,suede,65,7
hood,home,knit,crew,Loopback sweatshirt,Fallow Works,Olive,Cotton,cotton,85,2
linen,home,bottom,wide,Relaxed trousers,Cotton House,Off-white,Linen blend,blend,79,17"""


def seed(cfg: Config) -> None:
    migrate(cfg)
    today = cfg.now().date()

    def ago(days: int) -> str:
        return (today - timedelta(days=days)).isoformat()

    slugs = {}
    with connect(cfg, write=True) as db:
        if db.execute("SELECT count(*) FROM items").fetchone()[0]:
            raise ValueError(
                "Demo requires an empty wardrobe. Set HABITUS_DATA to a new directory."
            )
        for n, row in enumerate(csv.reader(CATALOGUE.splitlines())):
            key, reg, category, cut, name, brand, colour, fibre, material, price, rest = row
            path = Path(__file__).parent / "habitus" / "static" / "demo" / f"{key}.webp"
            slug = put_item(
                db,
                cfg,
                {
                    "register": reg,
                    "category": category,
                    "subcategory": cut,
                    "name": name,
                    "brand": brand,
                    "colours": [colour],
                    "fibre": fibre,
                    "care_class": material,
                    "price": price,
                    "size": "9" if category == "shoes" else "M",
                    "photo": photo(cfg, path.read_bytes()),
                    "purchased": ago(200 + n * 11),
                    "state": "off-season" if key == "linen" else "in-wardrobe",
                },
            )
            slugs[key] = slug
            for w in range(3 + (n * 7) % 14):
                select(db, cfg, {"items": [slug], "day": ago(int(rest) + w * (5 + n % 6))})
            if material == "leather":
                edit(
                    db,
                    cfg,
                    "care_events",
                    {
                        "item": slug,
                        "kind": "condition",
                        "done_date": ago(92 if key == "shoes" else 28 + n),
                    },
                )
            edit(
                db,
                cfg,
                "care_events",
                {"item": slug, "kind": "clean", "done_date": ago(10), "detail": "Routine care"},
            )
        for key, kind, days, detail in [
            ("ivory", "inspect", 0, "Check cuffs for pilling."),
            ("navysuit", "air", -2, "Air on a broad hanger."),
            ("denim", "clean", -6, "Cold wash inside out."),
            ("scarf", "store", None, "Fold into a breathable bag."),
        ]:
            edit(
                db,
                cfg,
                "care_events",
                {
                    "item": slugs[key],
                    "kind": kind,
                    "due_date": ago(days) if days is not None else None,
                    "detail": detail,
                },
            )
        for title, reg, keys in [
            ("Morning appointment", "work", ["coat", "ivory", "bottom", "shoes"]),
            ("After hours", "social", ["umber", "blackroll", "blackpant", "loafer"]),
            ("Sunday walk", "street", ["denim", "stripe", "jeans", "trainer"]),
        ]:
            select(
                db,
                cfg,
                {"name": title, "register": reg, "items": [slugs[k] for k in keys]},
                save=True,
            )
        for item, brand, reg, cat, price, status, age in [
            ("Felt house shoes", "Marle Studio", "home", "shoes", 72, "approved", 4),
            ("Tobacco suede belt", "Blackmere", "social", "accessory", 85, "pending", 15),
            ("Linen overshirt", "North Fell", "street", "jacket", 120, "pending", 8),
            ("Canvas tote", "Fallow Works", "street", "accessory", 45, "dropped", 34),
        ]:
            edit(
                db,
                cfg,
                "shopping",
                {
                    "item": item,
                    "brand": brand,
                    "register": reg,
                    "category": cat,
                    "price": price,
                    "price_asof": ago(age),
                    "status": status,
                },
            )
    recompute(cfg)
    with connect(cfg, write=True) as db:
        db.execute(
            """UPDATE care_events SET done_date=due_date WHERE rule_key IS NOT NULL
            AND kind IN ('air','inspect','clean') AND due_date<?""",
            (ago(1),),
        )
    recompute(cfg)


if __name__ == "__main__":
    try:
        seed(load())
        print("Seeded 30 garments and 3 looks.")
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
