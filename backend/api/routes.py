"""REST API (documented at /docs)."""
import asyncio
import json
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from ..agents import crew
from ..clinical import csv_import
from ..clinical.context_validator import validate_case
from ..config import SOFTWARE_VERSION, settings
from ..database import db, new_id, now_iso
from ..schemas import CandidateIn, ClinicalCaseIn, ReviewIn, TreatmentPlanIn, VerifyIn
from ..services import audit_service as audit, llm_service
from ..verification.rule_engine import all_rules, load_rule_set, rule_summary
from ..workflows.clinical_flow import WorkflowError, get_case, latest_report, workflow
from .streaming import sse_response
from ..schemas import ClinicianInterventionIn

router = APIRouter(prefix="/api")
_tasks = set()


def _wf(fn, *a, **k):
    try:
        return fn(*a, **k)
    except WorkflowError as e:
        raise HTTPException(e.status, str(e))


def _summary(c):
    return {"case_id": c["case_id"], "patient_id": c["patient_id"], "working_diagnosis": c["case"].get("working_diagnosis"),
            "presenting_complaint": c["case"].get("presenting_complaint"), "created_at": c["created_at"],
            "analysis_status": c.get("analysis_status"), "completeness_pct": c["validation"]["summary"]["completeness_pct"]}


# ---------------------------------------------------------------- system
@router.get("/health")
def health():
    return {"status": "ok", "software_version": SOFTWARE_VERSION, "time": now_iso()}


@router.get("/system/model-status")
def model_status():
    ms = llm_service.model_status()
    if ms.get("digest"):
        audit.set_model_digest(ms["digest"])
    return ms


@router.get("/system/status")
def system_status():
    engine, note = crew.resolve_engine()
    rs = load_rule_set()
    return {"software_version": SOFTWARE_VERSION, "database": db.health(), "model": model_status(),
            "engine": {"name": engine, "note": note, "crewai_installed": crew.crewai_installed(), "max_concurrent_inference": settings.ollama_max_concurrent},
            "rule_set_version": rs["version"], "rule_count": len(all_rules(rs)),
            "limits": {"num_ctx": settings.num_ctx, "max_tokens": settings.max_tokens, "correction_max_attempts": settings.correction_max_attempts},
            "counts": {c: db.col(c).count_documents({}) for c in ("clinical_cases", "diagnostic_reports", "medication_proposals", "verification_records", "audit_logs")}}


@router.get("/demo-case")
def demo_case():
    """Synthetic demonstration patient SYN-0001 from the bundled dataset (falls back to data/demo_case.json)."""
    for p in csv_import.load_bundled()["patients"]:
        if p["case"]["patient_id"] == "SYN-0001":
            return p["case"]
    raw = (settings.data_dir / "demo_case.json").read_text(encoding="utf-8").replace("__NOW__", datetime.now(timezone.utc).isoformat())
    d = json.loads(raw)
    d.pop("_comment", None)
    return d


# ---------------------------------------------------------------- patient registry (bundled dataset + CSV import)
def _validated_import(parsed):
    """Run Pydantic validation + context validation on each parsed row; bad rows are reported, not dropped silently."""
    good, errors = [], list(parsed["errors"])
    for p in parsed["patients"]:
        try:
            ClinicalCaseIn(**p["case"])
        except Exception as exc:  # noqa: BLE001
            errors.append({"row": None, "patient_id": p["case"].get("patient_id"), "error": "Schema error: " + str(exc)[:200]})
            continue
        v = validate_case(p["case"])
        p["summary"]["completeness_pct"] = v["summary"]["completeness_pct"]
        p["summary"]["blocking_errors"] = v["blocking_errors"]
        good.append(p)
    return {"patients": good, "errors": errors, "unknown_columns": parsed["unknown_columns"], "count": len(good)}


@router.get("/dataset/patients")
def dataset_patients():
    r = _validated_import(csv_import.load_bundled())
    return {"count": r["count"], "errors": r["errors"], "patients": [p["summary"] for p in r["patients"]]}


@router.get("/dataset/patients/{patient_id}")
def dataset_patient(patient_id: str):
    for p in csv_import.load_bundled()["patients"]:
        if p["case"]["patient_id"] == patient_id:
            return p["case"]
    raise HTTPException(404, "Patient not found in the bundled dataset")


@router.get("/dataset/patients.csv", response_class=PlainTextResponse)
def dataset_csv():
    return PlainTextResponse((settings.data_dir / "patients_50.csv").read_text(encoding="utf-8"), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=verimed_patients_50.csv"})


@router.get("/dataset/template.csv", response_class=PlainTextResponse)
def dataset_template():
    return PlainTextResponse(csv_import.template_csv(), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=verimed_template.csv"})


@router.post("/dataset/import")
def dataset_import(body: dict):
    text = body.get("csv_text")
    if not isinstance(text, str) or not text.strip():
        raise HTTPException(422, "csv_text is required")
    if len(text) > 5_000_000:
        raise HTTPException(413, "CSV is too large (limit 5 MB)")
    r = _validated_import(csv_import.parse_csv(text))
    audit.log_event("csv_imported", None, payload={"rows_ok": r["count"], "rows_rejected": len(r["errors"])})
    return r


@router.get("/stats")
def stats():
    ver = db.col("verification_records").find({})
    by = {"SAT": 0, "UNSAT": 0, "UNKNOWN": 0}
    for r in ver:
        by[r["status"]] = by.get(r["status"], 0) + 1
    corrected = sum(1 for p in db.col("medication_proposals").find({}) if len(p.get("revisions") or []) > 1 and p.get("final_verification_status") == "SAT")
    esc_n = sum(1 for e in db.col("audit_logs").find({}) if e["event_type"] == "emergency_escalation_surfaced")
    return {"cases": db.col("clinical_cases").count_documents({}), "reports": db.col("diagnostic_reports").count_documents({}),
            "verifications": by, "corrections_resolved": corrected, "escalations": esc_n}


# ---------------------------------------------------------------- patients & cases
@router.post("/cases/validate")
def validate_only(case: ClinicalCaseIn):
    v = validate_case(case.model_dump())
    v.pop("context")
    return v


@router.post("/cases", status_code=201)
def create_case(case: ClinicalCaseIn):
    data = case.model_dump()
    v = validate_case(data)
    if v["blocking_errors"]:
        raise HTTPException(422, {"message": "Case failed validation", "errors": v["blocking_errors"]})
    ctx = v.pop("context")
    pid = data["patient_id"].strip()
    if not db.col("patients").find_one({"patient_id": pid}):
        db.col("patients").insert_one({"patient_id": pid, "age": data["age"], "sex": data["sex"], "synthetic": data["synthetic"], "created_at": now_iso()})
    doc = {"case_id": new_id("case"), "patient_id": pid, "created_at": now_iso(), "updated_at": now_iso(), "case": data, "validation": v,
           "context": ctx, "analysis_status": "idle", "synthetic": data["synthetic"]}
    db.col("clinical_cases").insert_one(doc)
    audit.log_event("case_created", doc["case_id"], refs={"patient_id": pid}, payload={"completeness_pct": v["summary"]["completeness_pct"], "warnings": v["warnings"]})
    return {"case_id": doc["case_id"], "validation": v}


@router.post("/patients", status_code=201)
def create_patient(body: dict):
    pid = str(body.get("patient_id") or "").strip()
    if not pid:
        raise HTTPException(422, "patient_id is required")
    if db.col("patients").find_one({"patient_id": pid}):
        raise HTTPException(409, "Patient already exists")
    doc = {"patient_id": pid, "age": body.get("age"), "sex": body.get("sex"), "synthetic": bool(body.get("synthetic", True)), "created_at": now_iso()}
    db.col("patients").insert_one(doc)
    return doc


@router.get("/patients")
def list_patients():
    return db.col("patients").find({}, sort=[("created_at", -1)], limit=200)


@router.get("/patients/{patient_id}")
def get_patient(patient_id: str):
    p = db.col("patients").find_one({"patient_id": patient_id})
    if not p:
        raise HTTPException(404, "Patient not found")
    return {**p, "cases": [_summary(c) for c in db.col("clinical_cases").find({"patient_id": patient_id}, sort=[("created_at", -1)])]}


@router.get("/cases")
def list_cases(limit: int = Query(50, le=200)):
    return [_summary(c) for c in db.col("clinical_cases").find({}, sort=[("created_at", -1)], limit=limit)]


@router.get("/cases/{case_id}")
def get_case_ep(case_id: str):
    return _wf(get_case, case_id)


# ---------------------------------------------------------------- diagnostics
@router.post("/cases/{case_id}/diagnostic-analysis", status_code=202)
async def start_analysis(case_id: str):
    _wf(get_case, case_id)
    from ..workflows.clinical_flow import _running
    if case_id in _running:
        raise HTTPException(409, "An analysis is already running for this case.")
    t = asyncio.create_task(workflow.run_diagnostics(case_id))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return {"status": "started", "stream_url": f"/api/cases/{case_id}/diagnostic-stream"}


@router.get("/cases/{case_id}/diagnostic-stream")
async def diagnostic_stream(case_id: str, request: Request, after: int = 0):
    _wf(get_case, case_id)
    return sse_response(request, case_id, "diagnostic", after)


@router.get("/cases/{case_id}/diagnostic-report")
def diagnostic_report(case_id: str):
    rep = latest_report(case_id)
    if not rep:
        raise HTTPException(404, "No diagnostic report yet")
    return rep


@router.post("/cases/{case_id}/diagnostic-report/review")
def review_report(case_id: str, body: ReviewIn):
    return _wf(workflow.review, case_id, body.reviewer, body.acknowledged, body.note)


# ---------------------------------------------------------------- treatment
@router.post("/cases/{case_id}/treatment-plan", status_code=201)
async def treatment_plan(case_id: str, body: TreatmentPlanIn):
    try:
        return await workflow.plan_treatment(case_id, body.treatment_intent)
    except WorkflowError as e:
        raise HTTPException(e.status, str(e))


@router.get("/cases/{case_id}/medication-proposals")
def proposals(case_id: str):
    return db.col("medication_proposals").find({"case_id": case_id}, sort=[("created_at", -1)])


@router.post("/cases/{case_id}/intervene")
async def clinician_intervention(case_id: str, body: ClinicianInterventionIn):
    try:
        return await workflow.intervene(case_id, body)
    except WorkflowError as e:
        raise HTTPException(e.status, str(e))
    
    
@router.post("/cases/{case_id}/verify-medication")
async def verify_medication(case_id: str, body: VerifyIn):
    try:
        return await workflow.verify(case_id, body.candidate.model_dump(), body.run_correction, body.proposal_id)
    except WorkflowError as e:
        raise HTTPException(e.status, str(e))


@router.post("/cases/{case_id}/llm-self-check")
async def llm_self_check(case_id: str, body: dict):
    try:
        return await workflow.llm_self_check(case_id, CandidateIn(**(body.get("candidate") or {})).model_dump())
    except WorkflowError as e:
        raise HTTPException(e.status, str(e))


@router.get("/cases/{case_id}/verification-records")
def verification_records(case_id: str):
    return db.col("verification_records").find({"case_id": case_id}, sort=[("created_at", -1)])


@router.get("/verification")
def all_verifications(limit: int = Query(20, le=200)):
    return [{k: r[k] for k in ("verification_id", "case_id", "attempt", "status", "created_at", "rule_set_version")}
            | {"ingredient": r["normalized_candidate"].get("ingredient")} for r in db.col("verification_records").find({}, sort=[("created_at", -1)], limit=limit)]


@router.get("/verification/{verification_id}")
def verification_one(verification_id: str):
    r = db.col("verification_records").find_one({"verification_id": verification_id})
    if not r:
        raise HTTPException(404, "Verification record not found")
    return r


@router.get("/rules")
def rules():
    rs = load_rule_set()
    return {"rule_set_version": rs["version"], "files": rs["files"], "rules": [rule_summary(r) for r in all_rules(rs)]}


# ---------------------------------------------------------------- audit
@router.get("/cases/{case_id}/audit")
def case_audit(case_id: str):
    return audit.list_events(case_id)


@router.get("/audit")
def audit_all(limit: int = Query(200, le=1000)):
    return audit.list_events(None, limit)


@router.get("/audit-chain")
def audit_chain():
    return audit.verify_chain()
