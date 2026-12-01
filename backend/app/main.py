"""Elev Care API - FastAPI application entry point."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .db import connect, disconnect, get_db, iso, utcnow
from .routers import (analytics, auth, chatbot, complaints, components, elevators, ingest,
                      notifications, operations, sensors, simulator, stream)
from .services.ingestion import IngestionPipeline
from .services.ml import get_predictor, load_predictor
from .services.sensor_hub import SensorHub

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("elevcare")


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    # Model loading may train on first run (~1 min) - keep it off the event loop.
    await asyncio.to_thread(load_predictor, s.ml_artifact_path)
    db = await connect(s.mongo_url, s.mongo_db)
    if s.seed_on_startup:
        from .seed import seed

        if await seed(db, s):
            log.info("Database seeded with demo fleet")
    app.state.pipeline = IngestionPipeline(db, s.energy_tariff_inr_per_kwh)
    app.state.hub = SensorHub(db, app.state.pipeline)
    await app.state.hub.load()
    app.state.runner = None
    app.state.source = None
    app.state.motion = None
    if s.sim_enabled:
        from .services.lift_motion import LiftMotion
        from .services.runner import SimulatorRunner
        from .services.simulated_source import SimulatedSource

        app.state.motion = LiftMotion()
        await app.state.motion.start(db)
        app.state.hub.motion = app.state.motion
        app.state.source = SimulatedSource(db)
        app.state.source.motion = app.state.motion
        app.state.runner = SimulatorRunner(db, s, app.state.pipeline, app.state.source, app.state.hub,
                                           motion=app.state.motion)
        await app.state.runner.start()
    yield
    if app.state.runner:
        await app.state.runner.stop()
    if app.state.motion:
        await app.state.motion.stop()
    await app.state.hub.persist_state()
    await disconnect()


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(
        title=s.app_name,
        version="0.1.0",
        description="AI + physics-informed reliability prediction for elevator suspension components.",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origin_list,
        allow_origin_regex=s.cors_origin_regex or None,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    for r in (auth, elevators, components, analytics, complaints, chatbot, notifications,
              operations, simulator, ingest, sensors, stream):
        app.include_router(r.router)

    @app.get("/health", tags=["meta"])
    async def health():
        db_ok = True
        try:
            await get_db().command("ping")
        except Exception:
            db_ok = False
        return {"status": "ok" if db_ok else "degraded", "database": db_ok, "demo_login": s.demo_login_enabled,
                "model_version": get_predictor().version, "time": iso(utcnow())}

    return app


app = create_app()
