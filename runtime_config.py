import json
import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response


def resolve_api_base() -> str:
    raw = os.environ.get("EDU_API_URL", "").strip()
    if not raw:
        host = os.environ.get("EDU_API_HOST", "").strip()
        if host:
            if host.startswith("http://") or host.startswith("https://"):
                raw = host
            elif host.startswith("127.0.0.1") or host.startswith("localhost"):
                raw = f"http://{host}"
            else:
                raw = f"https://{host}"
    return raw.rstrip("/")


def mount_runtime_config(app: FastAPI) -> None:
    @app.get("/config.js")
    def runtime_config_js():
        payload = {"apiBase": resolve_api_base()}
        return Response(
            content=f"window.EDU_CONFIG = {json.dumps(payload)};\n",
            media_type="application/javascript",
        )


def enable_cors(app: FastAPI) -> None:
    origins_env = os.environ.get("EDU_CORS_ORIGINS", "*").strip()
    allow_origins = [o.strip() for o in origins_env.split(",") if o.strip()] or ["*"]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allow_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
