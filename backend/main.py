"""VeriMed-AI FastAPI application.  Run:  uvicorn backend.main:app --host 127.0.0.1 --port 8000"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api.routes import router
from .knowledge.routes import router as knowledge_router # <-- NEW
from .config import SOFTWARE_VERSION, settings
from .database import db
from .services import audit_service as audit, llm_service
from .verification.rule_engine import load_rule_set
from .workflows.clinical_flow import seed_rules

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("verimed")

@asynccontextmanager
async def lifespan(app):
    db.connect()
    load_rule_set(force=True)
    try: seed_rules()
    except Exception as exc: log.error("Could not seed rules: %s", exc)
    ms = llm_service.model_status()
    if ms.get("digest"): audit.set_model_digest(ms["digest"])
    if not ms["model_available"]: log.warning("Local model not ready: %s", ms["error"])
    yield

app = FastAPI(title="VeriMed-AI", version=SOFTWARE_VERSION, lifespan=lifespan,
              description="Experimental clinician-supervised clinical decision-support research prototype. Not a medical device.")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["GET", "POST"], allow_headers=["*"])

@app.middleware("http")
async def api_key_guard(request: Request, call_next):
    if settings.api_key and request.url.path.startswith("/api/") and request.url.path != "/api/health":
        if request.headers.get("x-api-key") != settings.api_key and request.query_params.get("api_key") != settings.api_key:
            return JSONResponse({"detail": "Missing or invalid API key"}, status_code=401)
    return await call_next(request)

@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    errs = [f"{'.'.join(str(p) for p in e['loc'][1:])}: {e['msg']}" for e in exc.errors()]
    return JSONResponse({"detail": {"message": "Invalid input", "errors": errs}}, status_code=422)

@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("Unhandled error on %s", request.url.path)
    return JSONResponse({"detail": "Internal error. See the server log."}, status_code=500)

app.include_router(router)
app.include_router(knowledge_router) # <-- NEW

@app.get("/app", include_in_schema=False)
def app_shell():
    return FileResponse(settings.frontend_dir / "app.html")

app.mount("/", StaticFiles(directory=str(settings.frontend_dir), html=True), name="frontend")