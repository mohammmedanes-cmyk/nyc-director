import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from director import routes as director_routes
from shared import auth_routes, ws_routes
from shared.database import init_db
from shared.runtime_config import enable_cors, mount_runtime_config
from student import routes as student_routes
from teacher import routes as teacher_routes

SHARED_DIR = BASE_DIR / "shared"
DIRECTOR_DIR = BASE_DIR / "director"

ENABLE_HUB = os.environ.get("EDU_ENABLE_HUB", "1").strip() == "1"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="New York Campus — Director Console", version="1.0.0", lifespan=lifespan)
enable_cors(app)
mount_runtime_config(app)

app.mount("/shared-assets", StaticFiles(directory=str(SHARED_DIR)), name="shared-assets")
app.mount("/director-assets", StaticFiles(directory=str(DIRECTOR_DIR)), name="director-assets")

# Director console UI + API
app.include_router(auth_routes.router)
app.include_router(director_routes.router)

# Shared API & WebRTC signaling hub for separated Student/Teacher Render websites
if ENABLE_HUB:
    app.include_router(student_routes.router)
    app.include_router(teacher_routes.router)
    app.include_router(ws_routes.router)


@app.get("/health")
def health():
    return {"status": "ok", "app": "director", "hub": ENABLE_HUB}


@app.get("/")
@app.get("/director")
def director_home():
    return FileResponse(str(DIRECTOR_DIR / "director.html"))
