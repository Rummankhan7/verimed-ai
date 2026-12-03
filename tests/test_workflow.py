"""End-to-end workflow with the mock model: diagnostics -> review gate -> verification -> correction -> audit."""
import asyncio
import json

import pytest

from backend.config import settings
from backend.database import db
from backend.workflows.clinical_flow import WorkflowError, workflow


def make_case(client_case=None):
    from backend.api.routes import create_case, demo_case
    from backend.schemas import ClinicalCaseIn
    return create_case(ClinicalCaseIn(**(client_case or demo_case())))["case_id"]


def test_demo_case_end_to_end(mock_llm, memory_db):
    cid = make_case()
    asyncio.run(workflow.run_diagnostics(cid))
    rep = db.col("diagnostic_reports").find_one({"case_id": cid})
    assert rep and len(rep["agent_results"]) == 3 and all(r["status"] == "completed" for r in rep["agent_results"])
    s = rep["synthesis"]
    assert s["overall_urgency"] == "critical" and s["verdict"] == "unresolved"          # configured rules + missing ECG/troponin
    assert any("ECG" in m for m in s["missing_from_case"]), "missing investigations must stay visible"
    assert rep["investigation_ranking"]["ranking"] and rep["investigation_ranking"]["experimental"]

    # safety gate: no treatment planning / verification before clinician review
    with pytest.raises(WorkflowError):
        asyncio.run(workflow.plan_treatment(cid, "review metformin"))
    with pytest.raises(WorkflowError):
        asyncio.run(workflow.verify(cid, {"medication_name": "Metformin"}, False))
    workflow.review(cid, "Dr Test", True, None)

    # AI candidate -> UNSAT (2000 mg/day at eGFR 32) -> bounded correction -> SAT revision
    pytest.importorskip("z3")
    prop = asyncio.run(workflow.plan_treatment(cid, "review ongoing metformin"))
    assert "pending formal verification" in prop["label"]
    out = asyncio.run(workflow.verify(cid, prop["candidate"], True, prop["proposal_id"]))
    assert [a["verification"]["status"] for a in out["attempts"]] == ["UNSAT", "SAT"]
    assert out["final_status"] == "SAT" and not out["abstained"]
    assert len(db.col("verification_records").find({"case_id": cid})) == 2        # failed attempt preserved

    chain = __import__("backend.services.audit_service", fromlist=["x"]).verify_chain()
    assert chain["valid"]


def test_correction_is_bounded_and_abstains(mock_llm, memory_db):
    pytest.importorskip("z3")
    cid = make_case()
    asyncio.run(workflow.run_diagnostics(cid))
    workflow.review(cid, "Dr Test", True, None)
    from mock_ollama import CANDIDATE
    import mock_ollama
    old = mock_ollama.REVISED
    mock_ollama.REVISED = {**CANDIDATE, "dose_value": 1000}          # planner keeps proposing an unsafe dose
    try:
        prop = asyncio.run(workflow.plan_treatment(cid, "review metformin"))
        out = asyncio.run(workflow.verify(cid, prop["candidate"], True, prop["proposal_id"]))
    finally:
        mock_ollama.REVISED = old
    assert len(out["attempts"]) == settings.correction_max_attempts + 1 and out["abstained"] and out["final_status"] == "UNSAT"


def test_audit_tamper_detection(mock_llm, memory_db):
    from backend.services import audit_service as audit
    audit.log_event("test_event", "case_t")
    assert audit.verify_chain()["valid"]
    doc = db.col("audit_logs")
    doc.docs[-1]["payload"] = {"tampered": True}        # in-memory collection: simulate record modification
    assert not audit.verify_chain()["valid"]


def test_api_validation_errors_are_readable(memory_db):
    from fastapi.testclient import TestClient
    from backend.main import app
    with TestClient(app) as c:
        assert c.get("/api/health").json()["status"] == "ok"
        r = c.post("/api/cases", json={"patient_id": "", "age": 500})
        assert r.status_code == 422 and "errors" in json.dumps(r.json())
        assert c.get("/api/cases/nope").status_code == 404
        assert c.get("/api/rules").json()["rules"]
