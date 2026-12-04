"""Patient-context validation: types, ranges, units, missing/stale/conflicting data, normalization.

Operates on plain dicts (output of ClinicalCaseIn.model_dump()). Missing data is NEVER treated as normal."""
import re
from datetime import datetime, timezone

from ..config import settings
from ..verification.medication_parser import normalize_ingredient

RANGES = {"heart_rate": (20, 300, "bpm"), "systolic_bp": (40, 300, "mmHg"), "diastolic_bp": (20, 200, "mmHg"),
          "respiratory_rate": (4, 70, "/min"), "spo2": (30, 100, "%"), "temperature_c": (30, 45, "°C")}
VITAL_LABELS = {"heart_rate": "Heart rate", "systolic_bp": "Systolic BP", "diastolic_bp": "Diastolic BP",
                "respiratory_rate": "Respiratory rate", "spo2": "SpO₂", "temperature_c": "Temperature"}

LAB_ALIASES = {
    "creatinine": "creatinine", "serum creatinine": "creatinine", "egfr": "egfr", "gfr": "egfr",
    "glucose": "glucose", "blood glucose": "glucose", "hba1c": "hba1c", "a1c": "hba1c",
    "wbc": "wbc", "white blood cells": "wbc", "white cell count": "wbc", "hemoglobin": "hemoglobin",
    "haemoglobin": "hemoglobin", "hb": "hemoglobin", "platelets": "platelets", "plt": "platelets",
    "ast": "ast", "alt": "alt", "lactate": "lactate", "troponin": "troponin", "hs-troponin": "troponin",
    "hs troponin": "troponin", "hs-ctn": "troponin",
}
# canonical unit, accepted-equivalent units, {other_unit: multiplier-to-canonical}, plausible range
LAB_SPEC = {
    "creatinine": ("mg/dL", {"mg/dl"}, {"umol/l": 1 / 88.4}, (0.1, 25)),
    "egfr": ("mL/min/1.73m²", {"ml/min/1.73m2", "ml/min"}, {}, (1, 200)),
    "glucose": ("mg/dL", {"mg/dl"}, {"mmol/l": 18.016}, (20, 1500)),
    "hba1c": ("%", {"%"}, {}, (3, 20)),
    "wbc": ("10^3/µL", {"10^3/ul", "k/ul", "x10^9/l", "10^9/l"}, {}, (0.1, 150)),
    "hemoglobin": ("g/dL", {"g/dl"}, {"g/l": 0.1}, (2, 25)),
    "platelets": ("10^3/µL", {"10^3/ul", "k/ul", "x10^9/l", "10^9/l"}, {}, (1, 2000)),
    "ast": ("U/L", {"u/l", "iu/l"}, {}, (1, 20000)),
    "alt": ("U/L", {"u/l", "iu/l"}, {}, (1, 20000)),
    "lactate": ("mmol/L", {"mmol/l"}, {"mg/dl": 1 / 9.01}, (0.1, 30)),
    "troponin": ("ng/L", {"ng/l", "pg/ml"}, {"ng/ml": 1000.0}, (0, 100000)),
}
KEY_LABS = ["creatinine", "egfr", "glucose", "hba1c", "wbc", "hemoglobin", "platelets", "ast", "alt", "lactate", "troponin"]


def _u(unit):
    return re.sub(r"\s+", "", (unit or "").lower().replace("µ", "u").replace("μ", "u").replace("²", "2"))


def _parse_ts(s):
    if not s:
        return None
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return "invalid"


def _age_hours(ts, now):
    return (now - ts).total_seconds() / 3600.0


def validate_case(case, now=None):
    now = now or datetime.now(timezone.utc)
    fields, errors, warnings = [], [], []

    def add(group, key, label, state, detail=""):
        fields.append({"group": group, "key": key, "label": label, "state": state, "detail": detail})

    # ---- required identity / reasoning fields
    for key, label in [("patient_id", "Patient / case ID"), ("presenting_complaint", "Presenting complaint"),
                       ("working_diagnosis", "Working diagnosis")]:
        if str(case.get(key) or "").strip():
            add("History", key, label, "available")
        else:
            add("History", key, label, "missing", "Required")
            errors.append(f"{label} is required.")
    age = case.get("age")
    if age is None:
        add("Demographics", "age", "Age", "missing", "Required")
        errors.append("Age is required.")
    elif not (0 <= age <= 120):
        add("Demographics", "age", "Age", "invalid", f"{age} is outside 0–120")
        errors.append(f"Age {age} is outside the plausible range 0–120.")
    else:
        add("Demographics", "age", "Age", "available")
    for key, label, lo, hi in [("weight_kg", "Weight (kg)", 0.3, 500), ("height_cm", "Height (cm)", 20, 260)]:
        v = case.get(key)
        if v is None:
            add("Demographics", key, label, "missing", "Needed for weight-based dosing" if key == "weight_kg" else "")
        elif not (lo <= v <= hi):
            add("Demographics", key, label, "invalid", f"{v} outside {lo}–{hi}")
            errors.append(f"{label} value {v} is outside {lo}–{hi}.")
        else:
            add("Demographics", key, label, "available")
    add("Demographics", "sex", "Sex", "available" if case.get("sex") else "missing")
    for key, label in [("symptom_duration", "Symptom duration"), ("symptom_severity", "Symptom severity")]:
        add("History", key, label, "available" if case.get(key) else "missing")

    # ---- vitals
    vit = case.get("vitals") or {}
    vts = _parse_ts(vit.get("recorded_at"))
    vstale = False
    if vts == "invalid":
        warnings.append("Vitals timestamp could not be parsed.")
    elif vts is not None:
        vstale = _age_hours(vts, now) > settings.stale_vitals_hours
    for key, (lo, hi, unit) in RANGES.items():
        v = vit.get(key)
        if v is None:
            add("Vitals", key, VITAL_LABELS[key], "missing")
        elif not (lo <= v <= hi):
            add("Vitals", key, VITAL_LABELS[key], "invalid", f"{v} {unit} outside {lo}–{hi}")
            errors.append(f"{VITAL_LABELS[key]} {v} {unit} is outside the plausible range {lo}–{hi}.")
        elif vstale:
            add("Vitals", key, VITAL_LABELS[key], "stale", f"recorded > {settings.stale_vitals_hours:g} h ago")
        else:
            add("Vitals", key, VITAL_LABELS[key], "available", "" if vts else "no timestamp supplied")
    s, d = vit.get("systolic_bp"), vit.get("diastolic_bp")
    if s is not None and d is not None and s <= d:
        for f in fields:
            if f["key"] in ("systolic_bp", "diastolic_bp"):
                f["state"], f["detail"] = "conflicting", "systolic BP must exceed diastolic BP"
        warnings.append("Systolic BP is not greater than diastolic BP: conflicting values.")

    # ---- labs (normalized)
    labs_norm = {}
    for lab in case.get("labs") or []:
        raw = (lab.get("name") or "").strip().lower()
        key = LAB_ALIASES.get(raw, raw).replace(".", "_").replace("$", "")
        if not key:
            continue
        if lab.get("value") is None:
            continue
        spec = LAB_SPEC.get(key)
        entry = {"name": key, "value": lab["value"], "unit": lab.get("unit"), "collected_at": lab.get("collected_at"),
                 "state": "available", "detail": ""}
        if spec:
            canon, equiv, conv, (lo, hi) = spec
            u = _u(lab.get("unit"))
            if not u or u in {_u(canon)} | equiv:
                entry["unit"] = canon
            elif u in conv:
                entry["value"] = round(lab["value"] * conv[u], 3)
                entry["unit"] = canon
                entry["detail"] = f"converted from {lab.get('unit')}"
            else:
                entry["state"], entry["detail"] = "invalid", f"unit '{lab.get('unit')}' not recognised for {key}; expected {canon}"
                errors.append(f"Lab '{key}': unit '{lab.get('unit')}' is not recognised and cannot be safely converted (expected {canon}).")
            if entry["state"] == "available" and not (lo <= entry["value"] <= hi):
                entry["state"], entry["detail"] = "invalid", f"{entry['value']} {canon} outside plausible range {lo}–{hi}"
                errors.append(f"Lab '{key}' value {entry['value']} {canon} is outside the plausible range {lo}–{hi}.")
        ts = _parse_ts(lab.get("collected_at"))
        if entry["state"] == "available" and isinstance(ts, datetime) and _age_hours(ts, now) > settings.stale_labs_hours:
            entry["state"], entry["detail"] = "stale", f"collected > {settings.stale_labs_hours:g} h ago"
        if key in labs_norm:  # duplicate lab entries with different values -> conflict
            if labs_norm[key]["value"] != entry["value"]:
                entry["state"], entry["detail"] = "conflicting", "multiple differing values supplied"
                warnings.append(f"Lab '{key}' was entered more than once with different values.")
        labs_norm[key] = entry
    for key in KEY_LABS:
        e = labs_norm.get(key)
        label = key.upper() if key in ("egfr", "wbc", "ast", "alt", "hba1c") else key.capitalize()
        if e is None:
            add("Labs", key, label, "missing")
        else:
            add("Labs", key, label, e["state"], e["detail"])

    # ---- explicit investigations
    inv_norm = []
    for inv in case.get("investigations") or []:
        inv_norm.append(inv)
        st = inv.get("status")
        add("Investigations", "inv_" + inv["name"].lower().replace(" ", "_"), inv["name"],
            "available" if st == "available" else "missing",
            "" if st == "available" else ("explicitly marked " + st.replace("_", " ")))

    # ---- medications / allergies
    meds, unidentified = [], []
    for m in case.get("medications") or []:
        ing = normalize_ingredient(m.get("active_ingredient") or m.get("name"))
        mm = dict(m)
        mm["ingredient"] = ing
        meds.append(mm)
        if not ing:
            unidentified.append(m.get("name") or "(unnamed)")
    ms = case.get("medication_status", "unknown")
    if ms == "unknown":
        add("Medications", "medication_status", "Current medication list", "missing", "status not declared")
    elif ms == "listed" and not meds:
        add("Medications", "medication_status", "Current medication list", "conflicting", "marked 'listed' but empty")
        warnings.append("Medication list is marked as listed but contains no entries.")
    else:
        add("Medications", "medication_status", "Current medication list", "available",
            "patient takes no medication" if ms == "none_taking" else f"{len(meds)} listed")
    for m in meds:
        miss = [k for k in ("dose_value", "dose_unit", "route", "frequency") if m.get(k) in (None, "")]
        if miss:
            add("Medications", "med_" + (m.get("ingredient") or m.get("name") or "x"), (m.get("name") or "Medication") + " details",
                "missing", "missing: " + ", ".join(miss))
    if unidentified:
        warnings.append("Active ingredient could not be identified for: " + ", ".join(unidentified))
    seen = {}
    for m in meds:
        if m["ingredient"] and m["ingredient"] in seen and (seen[m["ingredient"]].get("dose_value") != m.get("dose_value")):
            warnings.append(f"Medication '{m['ingredient']}' is listed more than once with different doses (conflicting).")
        if m["ingredient"]:
            seen.setdefault(m["ingredient"], m)
    als = case.get("allergy_status", "unknown")
    allergies = []
    for a in case.get("allergies") or []:
        allergies.append({**a, "ingredient": normalize_ingredient(a.get("substance")) or (a.get("substance") or "").strip().lower()})
    if als == "unknown":
        add("Allergies", "allergy_status", "Allergy status", "missing", "status not declared")
    elif als == "known" and not allergies:
        add("Allergies", "allergy_status", "Allergy status", "conflicting", "marked 'known' but none listed")
        warnings.append("Allergy status is 'known' but no allergy was listed.")
    else:
        add("Allergies", "allergy_status", "Allergy status", "available", "no known drug allergies" if als == "none_known" else f"{len(allergies)} listed")
    ing_set = {m["ingredient"] for m in meds if m["ingredient"]}
    for a in allergies:
        if a["ingredient"] in ing_set:
            warnings.append(f"Conflict: patient is documented as allergic to '{a['ingredient']}' but it is also a current medication.")
    add("History", "hepatic_impairment", "Hepatic impairment status",
        "missing" if case.get("hepatic_impairment") is None else "available")

    counts = {s: sum(1 for f in fields if f["state"] == s) for s in ("available", "missing", "stale", "conflicting", "invalid")}
    total = len(fields) or 1
    summary = {**counts, "total": len(fields), "completeness_pct": round(100 * counts["available"] / total)}
    context = {
        "patient_id": case.get("patient_id"), "age": case.get("age"), "sex": case.get("sex"),
        "weight_kg": case.get("weight_kg"), "height_cm": case.get("height_cm"),
        "presenting_complaint": case.get("presenting_complaint"), "symptom_duration": case.get("symptom_duration"),
        "symptom_severity": case.get("symptom_severity"), "symptoms": case.get("symptoms") or [],
        "history": case.get("history") or [], "known_conditions": case.get("known_conditions") or [],
        "clinical_notes": case.get("clinical_notes"), "working_diagnosis": case.get("working_diagnosis"),
        "hepatic_impairment": case.get("hepatic_impairment"), "vitals": vit, "labs": labs_norm,
        "investigations": inv_norm, "medication_status": ms, "medications": meds,
        "unidentified_medications": unidentified, "allergy_status": als, "allergies": allergies,
    }
    return {"fields": fields, "summary": summary, "blocking_errors": errors, "warnings": warnings, "context": context,
            "can_analyze": not errors}
