"""
HTTP API of the Model Engine. Thin routers over the common model, units,
nondimensionalization and the engine services; no physics here.

Correr localmente (desde la raiz del repo):
    uvicorn backend.main:app --reload --port 8000

Documentacion automatica interactiva en /docs una vez corriendo.
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from backend.origins import OriginGuard, allowed_hosts, allowed_pattern
from backend.body_limit import BodyLimit
from backend.api_adimensionalizacion import router as router_adimensionalizacion
from backend.api_unidades import router as router_unidades
from backend.api_modelo import router as router_modelo
from backend.api_plants import router as router_plants
from backend.routes_engine import router as router_engine


@asynccontextmanager
async def lifespan(_):
    # A served application keeps its compiled templates on disk; imports and tests do not.
    from core.modelo import template_store
    template_store.configure()
    yield


app = FastAPI(
    lifespan=lifespan,
    title="Simulador de Destilacion -- API",
    description="HTTP boundary of the Model Engine (common model, units, nondimensionalization, engine services).",
    version="0.1.0",
)
app.include_router(router_adimensionalizacion)
app.include_router(router_unidades)
app.include_router(router_modelo)
app.include_router(router_plants)

# A plant is small; its result carries every published series of its units. Inside CORS, so the page can read the refusal.
app.add_middleware(BodyLimit, limits={'/plants/calculation': 4 * 2 ** 20, '/plants/result': 64 * 2 ** 20})

# Only the application's own pages may call this API (backend/origins.py). The guard is added last, so it runs first.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=allowed_pattern(),
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(OriginGuard, pattern=allowed_pattern(), hosts=allowed_hosts())


@app.get("/salud")
def salud():
    return {"estado": "ok"}


# The legacy Process Simulation routes were deleted in cleanup step 4 (clean-4, 2026-10-29);
# the laboratory was deleted on 2026-10-22.
app.include_router(router_engine)
