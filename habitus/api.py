"""Single-worker ASGI service. Every successful domain write publishes a snapshot."""

import csv
import logging
import sqlite3
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal, TypeVar

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import Field, ValidationError
from starlette.middleware.base import RequestResponseEndpoint

from . import inbox
from .config import Config, load, private_host
from .db import DB, Missing, Row, connect, find, migrate
from .ingest import MAX_PHOTO, ingest, photo
from .records import Record, edit, explain, put_item, remove, select
from .render import enqueue, run_next
from .snapshot import read, recompute, refresh_inbox
from .vision import LocalVision

STATIC = Path(__file__).with_name("static")
T = TypeVar("T")
log = logging.getLogger(__name__)


class Import(Record):
    text: str = Field(max_length=4 * 1024 * 1024)
    format: Literal["csv", "json"]
    commit: bool = False


class Photos(Record):
    ids: list[int] = Field(min_length=1, max_length=5000)


class PhotoEdit(Photos):
    fields: inbox.Changes


class Render(Record):
    outfit_id: int | Literal["all"]


def create_app(config: Config | None = None, *, background: bool = True) -> FastAPI:
    cfg = config or load()
    migrate(cfg)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        stop = threading.Event()

        def periodic(fn: Callable[[], object], seconds: int) -> None:
            while not stop.is_set():
                try:
                    fn()
                except Exception:
                    log.exception("Background update failed")
                stop.wait(seconds)

        def analyse() -> None:
            model = LocalVision(cfg)
            try:
                while not stop.is_set():
                    try:
                        if inbox.analyse_next(cfg, model):
                            continue
                    except Exception:
                        log.exception("Photo inbox update failed")
                    stop.wait(1)
            finally:
                model.close()

        if background:
            if cfg.vision_model:
                threading.Thread(target=analyse, daemon=True).start()
            for fn, delay in (
                (lambda: recompute(cfg), cfg.refresh_minutes * 60),
                (lambda: run_next(cfg), 1),
            ):
                threading.Thread(target=periodic, args=(fn, delay), daemon=True).start()
        yield
        stop.set()

    app = FastAPI(
        title="Habitus", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )

    @app.middleware("http")
    async def boundary(request: Request, call_next: RequestResponseEndpoint) -> Response:
        origin = request.headers.get("origin")
        if (
            not private_host(request.url.hostname or "")
            or (
                request.client
                and request.client.host != "testclient"
                and not private_host(request.client.host)
            )
            or (origin and origin != f"{request.url.scheme}://{request.url.netloc}")
            or request.headers.get("sec-fetch-site") == "cross-site"
        ):
            return JSONResponse({"detail": "Private same-origin access only"}, 403)
        length = request.headers.get("content-length", "0")
        if not length.isdigit() or int(length) > MAX_PHOTO + 65536:
            return JSONResponse({"detail": "Request too large"}, 413)
        try:
            resp = await call_next(request)
        except Exception:
            log.exception("Unhandled request error")
            return JSONResponse({"detail": "Request failed. Check the local service log."}, 500)
        resp.headers.update(
            {
                "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
            }
        )
        return resp

    def problem(_: Request, exc: Exception) -> JSONResponse:
        status = 422
        detail = str(exc)
        if isinstance(exc, Missing):
            status = 404
        elif isinstance(exc, ValidationError):
            detail = explain(exc)
        elif isinstance(exc, sqlite3.IntegrityError):
            status = 409
            detail = "Duplicate or referenced record. Retire garments with history."
        elif isinstance(exc, (sqlite3.Error, OSError)):
            status = 503
            detail = "Local storage busy or inaccessible. Refresh before retrying."
        return JSONResponse({"detail": detail}, status)

    for err in (ValueError, sqlite3.Error, OSError, csv.Error):
        app.add_exception_handler(err, problem)

    def write(operation: Callable[[DB], T]) -> T:
        with connect(cfg, write=True) as db:
            result = operation(db)
        recompute(cfg)
        return result

    @app.get("/api/snapshot")
    def snapshot() -> Row:
        return read(cfg)

    @app.post("/api/refresh")
    def refresh() -> Row:
        return recompute(cfg)

    @app.get("/api/items")
    def items(
        register: str = "", category: str = "", colour: str = "", fibre: str = "", q: str = ""
    ) -> list[Row]:
        return [
            i
            for i in read(cfg)["items"]
            if (not register or i["register"] == register)
            and (not category or i["category"] == category)
            and (not colour or colour.casefold() in [v.casefold() for v in i["colours"]])
            and fibre.casefold() in (i["fibre"] or "").casefold()
            and q.casefold()
            in " ".join(
                str(i[k] or "") for k in ("name", "brand", "model", "slug", "notes")
            ).casefold()
        ]

    @app.get("/api/items/{slug}")
    def item(slug: str) -> Row:
        for entry in read(cfg)["items"]:
            if entry["slug"] == slug:
                return entry
        raise Missing("No such garment")

    @app.get("/api/inbox")
    def drafts() -> Row:
        return read(cfg)["inbox"]

    @app.post("/api/inbox")
    def capture(file: Annotated[UploadFile, File()]) -> Row:
        result = inbox.stage(cfg, file.file.read(MAX_PHOTO + 1), file.filename or "Photo")
        if not result.get("duplicate"):
            refresh_inbox(cfg)
        return result

    @app.patch("/api/inbox")
    def refine(data: PhotoEdit) -> Row:
        inbox.change(cfg, data.ids, data.fields.model_dump(by_alias=True, exclude_unset=True))
        return refresh_inbox(cfg)

    @app.post("/api/inbox/accept")
    def accept(data: Photos) -> Row:
        slugs = inbox.finish(cfg, data.ids, accept=True)
        recompute(cfg)
        return {"slugs": slugs}

    @app.post("/api/inbox/retry")
    def retry(data: Photos) -> Row:
        inbox.retry(cfg, data.ids)
        return refresh_inbox(cfg)

    @app.delete("/api/inbox")
    def discard(data: Photos) -> Row:
        inbox.finish(cfg, data.ids, accept=False)
        return refresh_inbox(cfg)

    @app.post("/api/photos")
    def upload(file: Annotated[UploadFile, File()]) -> Row:
        return {"photo": photo(cfg, file.file.read(MAX_PHOTO + 1))}

    @app.post("/api/items", status_code=201)
    def create_item(data: Row) -> Row:
        return {"slug": write(lambda db: put_item(db, cfg, data))}

    @app.patch("/api/items/{slug}")
    @app.put("/api/items/{slug}")
    def change_item(slug: str, data: Row) -> Row:
        return {"slug": write(lambda db: put_item(db, cfg, data, slug))}

    @app.delete("/api/items/{slug}")
    def delete_item(slug: str) -> Row:
        write(lambda db: remove(db, cfg, "items", slug))
        return {"deleted": slug}

    @app.post("/api/import")
    def bulk(data: Import) -> Row:
        with connect(cfg, write=data.commit) as db:
            result = ingest(db, cfg, data.text, data.format, commit=data.commit)
        if result["committed"]:
            recompute(cfg)
        return result

    @app.post("/api/wear-outfit")
    def worn(data: Row) -> Row:
        return {"count": write(lambda db: select(db, cfg, data))}

    @app.post("/api/save-outfit", status_code=201)
    def save(data: Row) -> Row:
        return {"id": write(lambda db: select(db, cfg, data, save=True))}

    @app.get("/api/renders")
    def renders() -> list[Row]:
        return read(cfg)["renders"]

    @app.post("/api/render", status_code=202)
    def render(data: Render) -> Row:
        return {"outfit_ids": write(lambda db: enqueue(db, cfg, data.outfit_id))}

    def crud(route: str, table: str) -> None:
        @app.get(route)
        def listing() -> Row | list[Row]:
            return read(cfg)["care" if table == "care_events" else "shopping"]

        @app.get(route + "/{key}")
        def detail(key: int) -> Row:
            with connect(cfg) as db:
                return find(db, table, key)

        @app.post(route, status_code=201)
        def create(data: Row) -> Row:
            return {"id": write(lambda db: edit(db, cfg, table, data))}

        @app.patch(route + "/{key}")
        @app.put(route + "/{key}")
        def change(key: int, data: Row) -> Row:
            return {"id": write(lambda db: edit(db, cfg, table, data, key))}

        @app.delete(route + "/{key}")
        def archive(key: int) -> Row:
            write(lambda db: remove(db, cfg, table, key))
            return {"archived": key}

    crud("/api/care", "care_events")
    crud("/api/shopping", "shopping")

    @app.get("/")
    def front() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    for name, path in (
        ("static", STATIC),
        ("drafts", cfg.data / "inbox"),
        ("photos", cfg.data / "photos"),
        ("thumbs", cfg.data / "thumbs"),
        ("renders", cfg.renders),
    ):
        app.mount("/" + name, StaticFiles(directory=path), name=name)
    return app
