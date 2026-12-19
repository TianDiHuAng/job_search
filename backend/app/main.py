from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import models  # noqa: F401  (ensure tables are registered on the metadata)
from app.config import get_settings
from app.db import Base, engine
from app.routers import (
    applications,
    auth,
    crawler,
    export,
    matching,
    materials,
    resume_parser,
    resumes,
    settings,
    templates,
)
from app.version import APP_NAME, APP_VERSION


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Keep the server usable without running alembic: ensure tables exist.
    Base.metadata.create_all(engine)
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="JobPilot API", lifespan=lifespan)

    # Allow the configured web frontend (default http://localhost:5173) to call
    # the API from a browser, including the Authorization header used by the
    # bearer-token auth flow.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[get_settings().web_base_url],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/version")
    def version() -> dict[str, str]:
        return {"name": APP_NAME, "version": APP_VERSION}

    app.include_router(auth.router)
    app.include_router(settings.router)
    app.include_router(resume_parser.router)
    app.include_router(resumes.router)
    app.include_router(templates.router)
    app.include_router(export.router)
    app.include_router(crawler.router)
    app.include_router(matching.router)
    app.include_router(materials.router)
    app.include_router(applications.router)

    return app


app = create_app()
