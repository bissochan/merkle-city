"""HTTP API for building cities, and the static site (`site/`, built into `site/dist`)
that drives it.

`POST /api/cities` takes lines of text, uploaded files or a bare root, writes the plan at
once and queues the Blender build; `GET /api/cities/{id}` reports its progress and
`GET /api/cities/{id}/{file}` serves `plan.json`, `city.png` and `city.glb`. A city's id
is its plan hash, so the same input is built once and then served from the cache.

One worker builds one city at a time: Blender is heavy, and a single small server should
not run several at once. Everything is configured through the environment (see
`.env.example`).
"""

import json
import os
import queue
import shutil
import tempfile
import threading
import time
from pathlib import Path, PurePosixPath
from typing import Annotated, Any

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from merkle_city.blender.runner import BlenderError, check_version, find_blender, run_build
from merkle_city.core.inputs import TooManyLeavesError, leaves_from_directory, leaves_from_lines
from merkle_city.core.merkle import merkle_root
from merkle_city.core.plan import ALGORITHM, ROOT_BLOCKS, build_plan, plan_hash, root_leaves
from merkle_city.core.validate import validate_plan
from merkle_city.summary import summary

load_dotenv()

SITE_DIR = Path(os.environ.get("SITE_DIR") or Path(__file__).resolve().parents[3] / "site/dist")
CACHE_DIR = Path(os.environ.get("CACHE_DIR") or "out/web").resolve()
ENGINE = (os.environ.get("RENDER_ENGINE") or "CYCLES").upper()
RESOLUTION = int(os.environ.get("WEB_RESOLUTION") or 1280)
MAX_LEAVES = int(os.environ.get("MAX_LEAVES") or 100_000)
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_BYTES") or 64 << 20)
MAX_TEXT_BYTES = int(os.environ.get("MAX_TEXT_BYTES") or 4 << 20)
MAX_CITIES = int(os.environ.get("MAX_CACHED_CITIES") or 200)
MAX_QUEUE = int(os.environ.get("MAX_QUEUE") or 20)
FILES = {"plan.json": "application/json", "city.png": "image/png",
         "city.glb": "model/gltf-binary"}  # fmt: skip


class Builds:
    """The queue of cities to build and the state of each, kept on disk in the cache: a
    city is done when its png and glb exist, failed when it has an `error.txt`."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.waiting: list[str] = []
        self.running: str | None = None
        self.jobs: queue.Queue[str] = queue.Queue()
        self.started = False

    def status(self, city: str) -> dict[str, Any]:
        folder = CACHE_DIR / city
        if not (folder / "plan.json").exists():
            raise HTTPException(404, "no such city")
        if (folder / "city.png").exists() and (folder / "city.glb").exists():
            return {"id": city, "status": "done"}
        if (folder / "error.txt").exists():
            return {"id": city, "status": "error",
                    "error": (folder / "error.txt").read_text("utf-8")}  # fmt: skip
        with self.lock:
            if self.running == city:
                return {"id": city, "status": "building"}
            if city in self.waiting:
                return {"id": city, "status": "queued", "ahead": self.waiting.index(city)}
        return {"id": city, "status": "missing"}

    def submit(self, city: str) -> None:
        with self.lock:
            if city == self.running or city in self.waiting:
                return
            if len(self.waiting) >= MAX_QUEUE:
                raise HTTPException(503, "too many cities waiting; try again in a few minutes")
            self.waiting.append(city)
            if not self.started:
                threading.Thread(target=self._work, daemon=True).start()
                self.started = True
        self.jobs.put(city)

    def _work(self) -> None:
        while True:
            city = self.jobs.get()
            with self.lock:
                self.waiting.remove(city)
                self.running = city
            folder = CACHE_DIR / city
            try:
                run_build(blender(), folder / "plan.json", folder, engine=ENGINE,
                          resolution=RESOLUTION, plan_hash=city)  # fmt: skip
                (folder / "city.blend").unlink(missing_ok=True)
            except (BlenderError, OSError) as error:
                (folder / "error.txt").write_text(str(error)[-2000:], "utf-8")
            finally:
                with self.lock:
                    self.running = None
                prune()


BUILDS = Builds()
_BLENDER: Path | None = None


def blender() -> Path:
    global _BLENDER
    if _BLENDER is None:
        found = find_blender(os.environ.get("BLENDER_PATH"))
        check_version(found, os.environ.get("BLENDER_VERSION", "5.2"))
        _BLENDER = found
    return _BLENDER


def prune() -> None:
    """Forget the oldest built cities beyond MAX_CACHED_CITIES."""
    folders = [f for f in CACHE_DIR.iterdir() if f.is_dir()] if CACHE_DIR.exists() else []
    done = sorted((f for f in folders if (f / "city.png").exists()),
                  key=lambda f: f.stat().st_mtime)  # fmt: skip
    for folder in done[: max(0, len(done) - MAX_CITIES)]:
        shutil.rmtree(folder, ignore_errors=True)


def _safe_path(name: str) -> PurePosixPath:
    """A relative path inside the upload folder, or a 400."""
    path = PurePosixPath(name.replace("\\", "/"))
    if path.is_absolute() or not path.parts or any(p in ("", ".", "..") for p in path.parts):
        raise HTTPException(400, f"bad file name: {name}")
    return path


async def _file_hashes(files: list[UploadFile]) -> list[bytes]:
    """Leaf hashes of uploaded files exactly as `merkle-city build DIRECTORY` gives them:
    each file's name is its path relative to the folder that was picked."""
    total = 0
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for upload in files:
            target = folder / _safe_path(upload.filename or "")
            if target.exists():
                raise HTTPException(400, f"the same file twice: {upload.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("wb") as out:
                while chunk := await upload.read(1 << 20):
                    total += len(chunk)
                    if total > MAX_UPLOAD_BYTES:
                        raise HTTPException(413, f"uploads over {MAX_UPLOAD_BYTES >> 20} MB")
                    out.write(chunk)
        try:
            leaves = leaves_from_directory(folder, max_leaves=MAX_LEAVES).leaves
        except TooManyLeavesError as error:
            raise HTTPException(413, str(error)) from error
    return [leaf.hash for leaf in leaves]


app = FastAPI(title="merkle-city", docs_url="/api/docs", redoc_url=None)
origins = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]
if origins:
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST"],
                       allow_headers=["*"])  # fmt: skip


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "algorithm": ALGORITHM, "engine": ENGINE, "resolution": RESOLUTION,
            "max_leaves": MAX_LEAVES, "max_upload_mb": MAX_UPLOAD_BYTES >> 20}  # fmt: skip


@app.post("/api/cities")
async def create_city(
    text: Annotated[str | None, Form()] = None,
    root: Annotated[str | None, Form()] = None,
    blocks: Annotated[int, Form(ge=1, le=ROOT_BLOCKS)] = ROOT_BLOCKS,
    files: Annotated[list[UploadFile] | None, File()] = None,
) -> dict[str, Any]:
    """Plan a city from exactly one of: `text` (one leaf per line), `files` (one leaf per
    file, named by their relative path) or `root` (64 hex digits); queue its build."""
    given = [text is not None and text != "", bool(files), bool(root)]
    if sum(given) != 1:
        raise HTTPException(400, "give exactly one of text, files or root")
    root_bytes = None
    if root:
        try:
            root_bytes = bytes.fromhex(root.strip())
        except ValueError as error:
            raise HTTPException(400, "the root is not hexadecimal") from error
        if len(root_bytes) != 32:
            raise HTTPException(400, "the root must be 64 hex digits")
        hashes = root_leaves(root_bytes, blocks)
    elif files:
        hashes = await _file_hashes(files)
    else:
        data = text.encode("utf-8")
        if len(data) > MAX_TEXT_BYTES:
            raise HTTPException(413, f"text over {MAX_TEXT_BYTES >> 20} MB")
        try:
            hashes = [leaf.hash for leaf in leaves_from_lines(data, max_leaves=MAX_LEAVES)]
        except TooManyLeavesError as error:
            raise HTTPException(413, str(error)) from error
    if not hashes:
        raise HTTPException(400, "the input has no leaves")
    plan = build_plan(hashes, root_bytes)
    problems = validate_plan(plan)
    if problems:
        raise HTTPException(500, f"the plan is invalid: {problems[0]}")
    city = plan_hash(plan)
    folder = CACHE_DIR / city
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / "plan.json").exists():
        (folder / "plan.json").write_text(json.dumps(plan, sort_keys=True), "utf-8")
    (folder / "error.txt").unlink(missing_ok=True)
    os.utime(folder, (time.time(), time.time()))
    if BUILDS.status(city)["status"] == "missing":
        BUILDS.submit(city)
    return {**BUILDS.status(city), "city": summary(plan),
            "merkle_root": (root_bytes or merkle_root(hashes)).hex()}  # fmt: skip


@app.get("/api/cities/{city}")
def city_status(city: str) -> dict[str, Any]:
    if len(city) != 64 or any(c not in "0123456789abcdef" for c in city):
        raise HTTPException(404, "no such city")
    status = BUILDS.status(city)
    plan = json.loads((CACHE_DIR / city / "plan.json").read_text("utf-8"))
    return {**status, "city": summary(plan)}


@app.get("/api/cities/{city}/{name}")
def city_file(city: str, name: str) -> FileResponse:
    if name not in FILES or len(city) != 64 or any(c not in "0123456789abcdef" for c in city):
        raise HTTPException(404, "no such file")
    path = CACHE_DIR / city / name
    if not path.exists():
        raise HTTPException(404, "not built yet")
    # A city's files never change: its id is the hash of its plan.
    forever = {"Cache-Control": "public, max-age=31536000, immutable"}
    return FileResponse(path, media_type=FILES[name], headers=forever)


if SITE_DIR.exists():
    app.mount("/", StaticFiles(directory=SITE_DIR, html=True), name="site")


def main() -> None:
    """`merkle-city-web`: serve the API and the site (HOST, PORT; default 0.0.0.0:7860)."""
    import uvicorn

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    uvicorn.run(app, host=os.environ.get("HOST") or "0.0.0.0",
                port=int(os.environ.get("PORT") or 7860))  # fmt: skip
