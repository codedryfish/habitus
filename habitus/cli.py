"""Command line entry point. All mutations use the same functions as the HTTP layer."""

import argparse
import csv
import json
import sqlite3
import sys
import time
from pathlib import Path

import uvicorn
from pydantic import ValidationError

from . import inbox
from .config import Config, load
from .db import DB, Row, connect, migrate, rows
from .ingest import MAX_PHOTO, ingest, photo
from .records import edit, explain, put_item, remove, select
from .render import enqueue, run_next
from .snapshot import read, recompute, refresh_inbox
from .vision import LocalVision


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="hab")
    commands = root.add_subparsers(dest="cmd", required=True)
    for cmd in (
        "serve",
        "refresh",
        "care-due",
        "stats",
        "shopping",
        "looks",
        "renders",
        "proposals",
    ):
        commands.add_parser(cmd)
    commands.add_parser("list").add_argument("category", nargs="?")
    for cmd in ("home", "show", "delete", "at", "wear", "photo", "update"):
        p = commands.add_parser(cmd)
        p.add_argument("slug")
        if cmd == "at":
            p.add_argument("location")
        if cmd == "wear":
            p.add_argument("register", nargs="?")
            for field in ("day", "weather", "note"):
                p.add_argument("--" + field)
        if cmd in ("photo", "update"):
            p.add_argument("file", type=Path)
    for cmd in ("save-look", "wear-outfit"):
        p = commands.add_parser(cmd)
        if cmd == "save-look":
            p.add_argument("name")
        p.add_argument("register")
        p.add_argument("items", nargs="+")
    for cmd in ("add", "import", "care-add", "shop-add", "care-update", "shop-update"):
        p = commands.add_parser(cmd)
        if "update" in cmd:
            p.add_argument("id", type=int)
        p.add_argument("file", type=Path)
        if cmd in ("add", "import"):
            p.add_argument("--preview", action="store_true")
    for cmd in ("care-done", "care-cancel", "shop-drop"):
        commands.add_parser(cmd).add_argument("id", type=int)
    photos = commands.add_parser("inbox", help="Capture, refine or approve photos")
    operations = photos.add_subparsers(dest="operation")
    operations.add_parser("add").add_argument("paths", type=Path, nargs="+")
    operations.add_parser("analyse")
    for op in ("edit", "accept", "discard", "retry"):
        command = operations.add_parser(op)
        command.add_argument("ids", type=int, nargs="+", metavar="ID")
        if op == "edit":
            command.add_argument("--fields", type=json.loads, required=True, metavar="JSON")
    render = commands.add_parser("render")
    render.add_argument("outfit_id")
    render.add_argument("--enqueue-only", action="store_true")
    return root


def mutate(db: DB, cfg: Config, a: argparse.Namespace) -> object:
    cmd = a.cmd
    if cmd in ("add", "import"):
        return ingest(
            db,
            cfg,
            a.file.read_text(encoding="utf-8-sig"),
            "csv" if a.file.suffix.lower() == ".csv" else "json",
            commit=not a.preview,
            local_dir=a.file.parent,
        )
    if cmd == "render":
        return enqueue(db, cfg, a.outfit_id)
    if cmd == "delete":
        return remove(db, cfg, "items", a.slug)
    if cmd == "wear":
        return select(
            db,
            cfg,
            {
                "items": [a.slug],
                "register": a.register,
                "day": a.day,
                "weather": a.weather,
                "note": a.note,
            },
        )
    if cmd in ("save-look", "wear-outfit"):
        return select(
            db,
            cfg,
            {"items": a.items, "register": a.register, "name": getattr(a, "name", None)},
            save=cmd == "save-look",
        )
    if cmd.startswith(("care-", "shop-")):
        table = "care_events" if cmd.startswith("care-") else "shopping"
        if cmd in ("care-cancel", "shop-drop"):
            return remove(db, cfg, table, a.id)
        fields = (
            {"done_date": cfg.now().date()}
            if cmd == "care-done"
            else json.loads(a.file.read_text())
        )
        return edit(db, cfg, table, fields, getattr(a, "id", None))
    patch: Row
    if cmd == "update":
        patch = json.loads(a.file.read_text())
    elif cmd == "photo":
        with a.file.open("rb") as file:
            patch = {"photo": photo(cfg, file.read(MAX_PHOTO + 1))}
    elif cmd == "at":
        patch = {"location": a.location}
    else:
        patch = {"location": "home", "state": "in-wardrobe"}
    return put_item(db, cfg, patch, a.slug)


def inbox_command(a: argparse.Namespace, cfg: Config) -> object:
    if not a.operation:
        return refresh_inbox(cfg)
    if a.operation == "add":
        results = []
        for path in a.paths:
            files = (
                sorted(
                    p
                    for p in path.iterdir()
                    if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".heif", ".heic"}
                )
                if path.is_dir()
                else [path]
            )
            for file in files:
                try:
                    if not file.is_file():
                        raise ValueError("Expected an image file")
                    with file.open("rb") as stream:
                        outcome = inbox.stage(cfg, stream.read(MAX_PHOTO + 1), file.name)
                except (ValueError, OSError) as exc:
                    outcome = {"error": str(exc)}
                results.append({"file": file.name, **outcome})
                refresh_inbox(cfg)
        return {
            "results": results,
            "valid": bool(results) and all("error" not in r for r in results),
        }
    if a.operation == "analyse":
        if not cfg.vision_model:
            raise ValueError("Configure a local vision model first")
        model = LocalVision(cfg)
        try:
            while inbox.analyse_next(cfg, model):
                pass
        finally:
            model.close()
    elif a.operation == "edit":
        inbox.change(cfg, a.ids, a.fields)
    elif a.operation == "retry":
        inbox.retry(cfg, a.ids)
    elif a.operation == "accept":
        slugs = inbox.finish(cfg, a.ids, accept=True)
        recompute(cfg)
        return {"slugs": slugs}
    elif a.operation == "discard":
        inbox.finish(cfg, a.ids, accept=False)
    return refresh_inbox(cfg)


def dispatch(a: argparse.Namespace, cfg: Config) -> object:
    migrate(cfg)
    cmd = a.cmd
    if cmd == "inbox":
        return inbox_command(a, cfg)
    if cmd == "serve":
        from .api import create_app

        uvicorn.run(create_app(cfg), host=cfg.host, port=cfg.port, proxy_headers=False)
        return None
    if cmd == "refresh":
        return recompute(cfg)["updated_at"]
    if cmd in ("show", "list", "care-due", "stats", "shopping", "looks", "proposals", "renders"):
        snapshot = read(cfg)
        if snapshot["today"] != cfg.now().date().isoformat():
            snapshot = recompute(cfg)
        if cmd == "show":
            for item in snapshot["items"]:
                if item["slug"] == a.slug:
                    return item
            raise ValueError(f"No such garment: {a.slug}")
        if cmd == "list":
            return [i for i in snapshot["items"] if not a.category or i["category"] == a.category]
        if cmd == "care-due":
            return {k: snapshot["care"][k] for k in ("overdue", "today", "upcoming", "undated")}
        return snapshot["outfits" if cmd == "looks" else cmd]
    with connect(cfg, write=True) as db:
        result = mutate(db, cfg, a)
    if cmd in ("add", "import") and (a.preview or not result["valid"]):
        return result
    recompute(cfg)
    if cmd == "render" and not a.enqueue_only:
        while True:
            with connect(cfg) as db:
                jobs = [
                    j for j in rows(db, "SELECT * FROM render_jobs") if j["outfit_id"] in result
                ]
            if all(j["status"] in ("failed", "done") for j in jobs):
                if any(j["error"] for j in jobs):
                    raise ValueError("; ".join(j["error"] for j in jobs if j["error"]))
                return jobs
            if not run_next(cfg):
                time.sleep(1)
    return result


def main() -> int:
    try:
        result = dispatch(parser().parse_args(), load())
        if result is not None:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        return int(isinstance(result, dict) and result.get("valid") is False)
    except (OSError, ValueError, sqlite3.Error, csv.Error, TypeError, KeyError) as exc:
        print(explain(exc) if isinstance(exc, ValidationError) else str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
