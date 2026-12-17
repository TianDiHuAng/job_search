from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import models  # noqa: F401  (ensure tables are registered on the metadata)
from app.db import Base, engine
from app.routers import auth, resumes, settings, templates


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Keep the server usable without running alembic: ensure tables exist.
    Base.metadata.create_all(engine)
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="JobPilot API", lifespan=lifespan)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(auth.router)
    app.include_router(settings.router)
    app.include_router(resumes.router)
    app.include_router(templates.router)

    return app


app = create_app()
