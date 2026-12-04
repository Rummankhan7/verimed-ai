"""CSV -> clinical case conversion (pure Python; the API layer validates the result with Pydantic).

One row = one patient. Multi-value cells use ';' between items. Medications use
`ingredient|dose|unit|route|frequency` and allergies use `substance|reaction|severity`.
Blank cells mean "not recorded" and become explicit missing data downstream (never 'normal')."""
import csv
import io
from datetime import datetime, timedelta, timezone

from ..config import settings

COLUMNS = ["patient_id", "scenario", "age", "sex", "weight_kg", "height_cm", "presenting_complaint", "symptom_duration", "symptom_severity",
           "symptoms", "history", "known_conditions", "clinical_notes", "working_diagnosis", "hepatic_impairment", "hr", "sbp", "dbp", "rr", "spo2",
           "temp_c", "vitals_hours_ago", "creatinine", "egfr", "glucose", "hba1c", "wbc", "hemoglobin", "platelets", "ast", "alt", "lactate",
           "troponin", "labs_hours_ago", "ecg_status", "ecg_result", "serial_troponin_status", "serial_troponin_result", "medication_status",
           "medications", "allergy_status", "allergies"]
REQUIRED = ["patient_id", "age", "presenting_complaint", "working_diagnosis"]
LABS = [("creatinine", "mg/dL"), ("egfr", "mL/min/1.73m²"), ("glucose", "mg/dL"), ("hba1c", "%"), ("wbc", "10^3/µL"), ("hemoglobin", "g/dL"),
        ("platelets", "10^3/µL"), ("ast", "U/L"), ("alt", "U/L"), ("lactate", "mmol/L"), ("troponin", "ng/L")]
INV_STATES = {"available", "not_available", "pending"}
_cache = {}


class RowError(ValueError):
    pass


def _s(row, k):
    v = (row.get(k) or "").strip()
    return v or None


def _num(row, k):
    v = _s(row, k)
    if v is None:
        return None
    try:
        return float(v)
    except ValueError:
        raise RowError(f"column '{k}' must be a number, got '{v}'")


def _list(row, k):
    return [x.strip() for x in (row.get(k) or "").split(";") if x.strip()]


def _iso(hours_ago, now):
    return (now - timedelta(hours=hours_ago or 0)).isoformat()


def row_to_case(row, now=None):
    now = now or datetime.now(timezone.utc)
    for k in REQUIRED:
        if not _s(row, k):
            raise RowError(f"required value '{k}' is empty")
    v_at, l_at = _iso(_num(row, "vitals_hours_ago"), now), _iso(_num(row, "labs_hours_ago"), now)
    labs = []
    for name, unit in LABS:
        val = _num(row, name)
        if val is not None:
            labs.append({"name": name, "value": val, "unit": unit, "collected_at": l_at})
    inv = []
    for name, st_col, res_col in (("ECG", "ecg_status", "ecg_result"), ("Serial hs-troponin", "serial_troponin_status", "serial_troponin_result")):
        st = (_s(row, st_col) or "not_available").lower()
        if st not in INV_STATES:
            raise RowError(f"column '{st_col}' must be one of {sorted(INV_STATES)}")
        inv.append({"name": name, "status": st, "result": _s(row, res_col)})
    meds = []
    for item in _list(row, "medications"):
        p = [x.strip() for x in item.split("|")]
        if len(p) < 5:
            raise RowError(f"medication '{item}' must be ingredient|dose|unit|route|frequency")
        try:
            dose = float(p[1])
        except ValueError:
            raise RowError(f"medication '{item}' has a non-numeric dose")
        meds.append({"name": p[0].title(), "active_ingredient": p[0].lower(), "dose_value": dose, "dose_unit": p[2], "route": p[3], "frequency": p[4]})
    allergies = []
    for item in _list(row, "allergies"):
        p = [x.strip() for x in item.split("|")]
        allergies.append({"substance": p[0], "reaction": p[1] if len(p) > 1 else None, "severity": p[2] if len(p) > 2 else None})
    ms = (_s(row, "medication_status") or ("listed" if meds else "unknown")).lower()
    als = (_s(row, "allergy_status") or ("known" if allergies else "unknown")).lower()
    hep = (_s(row, "hepatic_impairment") or "").lower()
    return {
        "patient_id": _s(row, "patient_id"), "age": _num(row, "age"), "sex": _s(row, "sex"), "weight_kg": _num(row, "weight_kg"), "height_cm": _num(row, "height_cm"),
        "presenting_complaint": _s(row, "presenting_complaint"), "symptom_duration": _s(row, "symptom_duration"), "symptom_severity": _s(row, "symptom_severity"),
        "symptoms": _list(row, "symptoms"), "history": _list(row, "history"), "known_conditions": _list(row, "known_conditions"),
        "clinical_notes": _s(row, "clinical_notes"), "working_diagnosis": _s(row, "working_diagnosis"),
        "hepatic_impairment": True if hep in ("yes", "true", "1") else False if hep in ("no", "false", "0") else None,
        "vitals": {"heart_rate": _num(row, "hr"), "systolic_bp": _num(row, "sbp"), "diastolic_bp": _num(row, "dbp"), "respiratory_rate": _num(row, "rr"),
                   "spo2": _num(row, "spo2"), "temperature_c": _num(row, "temp_c"), "recorded_at": v_at},
        "labs": labs, "investigations": inv, "medication_status": ms, "medications": meds, "allergy_status": als, "allergies": allergies, "synthetic": True,
    }


def summarize(case, scenario=None):
    egfr = next((l["value"] for l in case["labs"] if l["name"] == "egfr"), None)
    return {"patient_id": case["patient_id"], "age": case["age"], "sex": case["sex"], "presenting_complaint": case["presenting_complaint"],
            "working_diagnosis": case["working_diagnosis"], "scenario": scenario, "egfr": egfr,
            "medications": ", ".join(m["active_ingredient"] for m in case["medications"]) or "—"}


def parse_csv(text):
    """Returns {'patients': [{'summary','case'}], 'errors': [{'row','patient_id','error'}], 'unknown_columns': [...], 'missing_columns': [...]}."""
    reader = csv.DictReader(io.StringIO((text or "").lstrip("\ufeff")))
    header = [h.strip().lower() for h in (reader.fieldnames or [])]
    reader.fieldnames = header
    res = {"patients": [], "errors": [], "unknown_columns": [h for h in header if h not in COLUMNS],
           "missing_columns": [c for c in REQUIRED if c not in header]}
    if res["missing_columns"]:
        res["errors"].append({"row": 1, "patient_id": None, "error": "CSV is missing required column(s): " + ", ".join(res["missing_columns"])})
        return res
    now, seen = datetime.now(timezone.utc), set()
    for n, row in enumerate(reader, start=2):
        pid = (row.get("patient_id") or "").strip() or None
        try:
            if pid in seen:
                raise RowError("duplicate patient_id in file")
            case = row_to_case(row, now)
            seen.add(pid)
            res["patients"].append({"summary": summarize(case, _s(row, "scenario")), "case": case})
        except RowError as exc:
            res["errors"].append({"row": n, "patient_id": pid, "error": str(exc)})
    return res


def load_bundled():
    """Bundled 50-patient dataset (re-read when the file changes; timestamps are refreshed on each call)."""
    path = settings.data_dir / "patients_50.csv"
    if not path.exists():
        return {"patients": [], "errors": [{"row": 0, "patient_id": None, "error": f"{path.name} not found"}], "unknown_columns": [], "missing_columns": []}
    return parse_csv(path.read_text(encoding="utf-8"))


def template_csv():
    return ",".join(COLUMNS) + "\r\n"
