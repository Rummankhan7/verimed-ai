"""Parser, rule engine and Z3 verification tests (no LLM involved)."""
import pytest

from backend.clinical.context_validator import validate_case
from backend.verification.medication_parser import normalize_candidate, normalize_ingredient, parse_frequency
from backend.verification.rule_engine import all_rules, build_plan, load_rule_set


def ctx(**over):
    case = {"patient_id": "T", "age": 58, "presenting_complaint": "x", "working_diagnosis": "y", "weight_kg": 80,
            "vitals": {}, "labs": [{"name": "egfr", "value": 32, "unit": "mL/min/1.73m²"}, {"name": "creatinine", "value": 2.1, "unit": "mg/dL"}],
            "investigations": [], "medication_status": "listed", "medications": [{"name": "Metformin", "route": "oral"}],
            "allergy_status": "none_known", "allergies": [], "hepatic_impairment": False}
    case.update(over)
    return validate_case(case)["context"]


def cand(**over):
    c = {"medication_name": "Metformin", "active_ingredient": "metformin", "dose_value": 500, "dose_unit": "mg", "route": "oral", "frequency": "BID",
         "is_new_start": False, "replaces_current_medication": True}
    c.update(over)
    return c


def verify(c, context):
    pytest.importorskip("z3")
    from backend.verification.z3_verifier import verify_plan
    return verify_plan(build_plan(normalize_candidate(c, context), context))


# ---- parser / normalization
def test_ingredient_aliases():
    assert normalize_ingredient("Glucophage 500 mg tablets") == "metformin"
    assert normalize_ingredient("Tylenol") == "acetaminophen"


def test_unit_conversion_and_daily_dose():
    n = normalize_candidate({"medication_name": "x", "active_ingredient": "metformin", "dose_value": 1, "dose_unit": "g", "route": "PO", "frequency": "BID"})
    assert n["single_dose_mg"] == 1000 and n["daily_dose_mg"] == 2000 and n["complete"]


def test_ambiguous_units_are_not_silently_converted():
    n = normalize_candidate({"medication_name": "x", "active_ingredient": "metformin", "dose_value": 2, "dose_unit": "tablets", "route": "oral", "frequency": "od"})
    assert not n["complete"] and n["daily_dose_mg"] is None
    assert normalize_candidate({"medication_name": "x", "dose_value": 5, "dose_unit": "ml", "route": "oral", "frequency": "od"})["complete"] is False


def test_prn_frequency_is_ambiguous():
    assert parse_frequency("PRN")[0] is None and parse_frequency("every 6 hours")[0] == 4


def test_weight_based_needs_weight():
    n = normalize_candidate({"medication_name": "x", "active_ingredient": "ibuprofen", "dose_value": 10, "dose_unit": "mg/kg", "route": "oral", "frequency": "TID"}, {})
    assert not n["complete"]


def test_rule_files_are_valid_and_sourced():
    for r in all_rules(load_rule_set(force=True)):
        assert r["source"]["title"] and r["rule_version"] and r["effective_date"] and r["review_status"].startswith("UNVERIFIED")


def test_context_validator_states():
    v = validate_case({"patient_id": "T", "age": 58, "presenting_complaint": "x", "working_diagnosis": "y", "vitals": {"heart_rate": 900},
                       "labs": [{"name": "creatinine", "value": 180, "unit": "umol/L"}, {"name": "lactate", "value": 2, "unit": "furlongs"}]})
    assert any("Heart rate" in e for e in v["blocking_errors"]) and any("furlongs" in e for e in v["blocking_errors"])
    assert v["context"]["labs"]["creatinine"]["value"] == pytest.approx(2.036, abs=0.01)  # safe explicit conversion
    assert any(f["key"] == "egfr" and f["state"] == "missing" for f in v["fields"])


# ---- Z3 verification
def test_unsat_when_renal_dose_limit_violated():
    r = verify(cand(dose_value=1000), ctx())          # 2000 mg/day at eGFR 32
    assert r["status"] == "UNSAT" and "MET-RENAL-002" in [e["rule_id"] for e in r["failed"]]
    assert "MET-RENAL-002" in r["unsat_core"]["rules"] and "egfr" in r["unsat_core"]["facts"]


def test_absolute_contraindication_below_egfr_30():
    c = ctx(labs=[{"name": "egfr", "value": 25, "unit": "mL/min/1.73m²"}])
    r = verify(cand(), c)
    assert r["status"] == "UNSAT" and "MET-RENAL-001" in [e["rule_id"] for e in r["failed"]]


def test_sat_with_encoded_constraints_passed():
    r = verify(cand(dose_value=500), ctx())           # 1000 mg/day, eGFR 32
    assert r["status"] == "SAT" and r["requires_clinician_review"] and "NOT" not in r["headline"]
    assert "does not establish clinical safety" in r["disclaimer"]


def test_missing_egfr_fails_closed_to_unknown():
    c = ctx(labs=[])
    r = verify(cand(), c)
    assert r["status"] == "UNKNOWN" and any("eGFR" in m["item"] for m in r["missing_information"])


def test_missing_candidate_dose_fails_closed():
    r = verify(cand(dose_value=None), ctx())
    assert r["status"] == "UNKNOWN"


def test_unknown_drug_has_no_coverage_and_is_unknown():
    r = verify({"medication_name": "Pantoprazole", "dose_value": 40, "dose_unit": "mg", "route": "oral", "frequency": "od", "is_new_start": True}, ctx())
    assert r["status"] == "UNKNOWN" and r["coverage_gaps"]


def test_unknown_medication_list_fails_closed():
    r = verify(cand(), ctx(medication_status="unknown", medications=[]))
    assert r["status"] == "UNKNOWN" and any("medication" in m["item"].lower() for m in r["missing_information"])


def test_exact_allergy_is_hard_violation():
    c = ctx(allergy_status="known", allergies=[{"substance": "Metformin"}])
    r = verify(cand(), c)
    assert r["status"] == "UNSAT" and "ALG-EXACT-001" in [e["rule_id"] for e in r["failed"]]


def test_class_allergy_and_interaction_are_warnings_not_prohibitions():
    c = ctx(labs=[{"name": "egfr", "value": 80, "unit": "mL/min/1.73m²"}], allergy_status="known", allergies=[{"substance": "naproxen"}],
            medications=[{"name": "Warfarin", "route": "oral"}], hepatic_impairment=False)
    r = verify({"medication_name": "Ibuprofen", "dose_value": 400, "dose_unit": "mg", "route": "oral", "frequency": "TID", "is_new_start": True}, c)
    ids = [e["rule_id"] for e in r["warnings"]]
    assert "ALG-CLASS-001" in ids and "INT-WARF-IBU-001" in ids and r["status"] == "SAT" and r["has_warnings"]


def test_duplicate_ingredient_detected():
    r = verify(cand(replaces_current_medication=False, dose_value=500), ctx())
    assert "DUP-001" in [e["rule_id"] for e in r["warnings"]]


def test_acetaminophen_daily_max():
    c = ctx(medications=[])
    c["medication_status"] = "none_taking"
    r = verify({"medication_name": "Paracetamol", "dose_value": 1000, "dose_unit": "mg", "route": "oral", "frequency": "q4h"}, c)
    assert r["status"] == "UNSAT" and "APAP-DOSE-001" in [e["rule_id"] for e in r["failed"]]   # 6000 mg/day


def test_solver_failure_never_reads_as_success(monkeypatch):
    pytest.importorskip("z3")
    import backend.verification.z3_verifier as zv
    monkeypatch.setattr(zv, "_evaluate_rule", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    c = ctx()
    r = zv.verify_plan(build_plan(normalize_candidate(cand(dose_value=500), c), c))
    assert r["status"] == "UNKNOWN" and r["error"]
