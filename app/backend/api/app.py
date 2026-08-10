from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.api.paths import FRONTEND_ROOT
from backend.api.routers.audit import router as audit_router
from backend.api.routers.approvals import router as approvals_router
from backend.api.routers.cases import router as cases_router
from backend.api.routers.configuration import router as configuration_router
from backend.api.routers.documents import router as documents_router
from backend.api.routers.intake import router as intake_router
from backend.api.routers.live_runs import router as live_runs_router
from backend.api.routers.public_auth import router as public_auth_router
from backend.api.routers.revisions import router as revisions_router
from backend.api.routers.runs import router as runs_router
from backend.api.routers.security_review import router as security_review_router


app = FastAPI(title="OPC MIS Live App", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"], expose_headers=["X-Run-ID"])
app.mount("/static", StaticFiles(directory=str(FRONTEND_ROOT)), name="static")
app.include_router(public_auth_router)
app.include_router(configuration_router)
app.include_router(audit_router)
app.include_router(approvals_router)
app.include_router(cases_router)
app.include_router(documents_router)
app.include_router(intake_router)
app.include_router(live_runs_router)
app.include_router(revisions_router)
app.include_router(runs_router)
app.include_router(security_review_router)
