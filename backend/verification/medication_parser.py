"""Medication normalization. Pure Python (no LLM). Ambiguity is reported, never silently resolved."""
import re

ALIASES = {
    "glucophage": "metformin", "metformin hcl": "metformin", "metformin hydrochloride": "metformin",
    "tylenol": "acetaminophen", "paracetamol": "acetaminophen", "crocin": "acetaminophen", "dolo": "acetaminophen",
    "advil": "ibuprofen", "motrin": "ibuprofen", "brufen": "ibuprofen",
    "coumadin": "warfarin", "jantoven": "warfarin",
    "asa": "aspirin", "acetylsalicylic acid": "aspirin", "ecosprin": "aspirin",
    "protonix": "pantoprazole", "prilosec": "omeprazole", "augmentin": "amoxicillin",
    "amoxycillin": "amoxicillin", "naprosyn": "naproxen", "voltaren": "diclofenac",
}
FREQ = {"od": 1, "qd": 1, "daily": 1, "once daily": 1, "once a day": 1, "qday": 1, "qhs": 1, "nocte": 1, "hs": 1,
        "bid": 2, "bd": 2, "twice daily": 2, "twice a day": 2, "tid": 3, "tds": 3, "three times daily": 3,
        "qid": 4, "qds": 4, "four times daily": 4, "q12h": 2, "q8h": 3, "q6h": 4, "q4h": 6, "q24h": 1}
ROUTES = {"oral": "oral", "po": "oral", "by mouth": "oral", "iv": "iv", "intravenous": "iv", "im": "im",
          "intramuscular": "im", "sc": "sc", "subcutaneous": "sc", "topical": "topical", "inhaled": "inhaled",
          "pr": "rectal", "rectal": "rectal", "sl": "sublingual"}
MASS = {"mg": 1.0, "g": 1000.0, "mcg": 0.001, "ug": 0.001, "µg": 0.001, "μg": 0.001}
COUNT_UNITS = {"tablet", "tablets", "tab", "tabs", "capsule", "capsules", "cap", "caps"}


def normalize_ingredient(text):
    if not text:
        return None
    t = re.sub(r"\(.*?\)", " ", str(text).lower())
    t = re.sub(r"\b\d+(\.\d+)?\s*(mg|g|mcg|ug|ml|%)\b", " ", t)
    t = re.sub(r"\b(tablets?|tabs?|capsules?|caps?|er|xr|sr|ir|injection|syrup)\b", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" ,.-")
    if not t:
        return None
    return ALIASES.get(t, t)


def parse_frequency(freq):
    """Returns (times_per_day | None, problem | None)."""
    if freq is None or str(freq).strip() == "":
        return None, "frequency missing"
    f = re.sub(r"\s+", " ", str(freq).strip().lower().replace(".", ""))
    if "prn" in f or "as needed" in f:
        return None, "PRN / as-needed frequency has no defined maximum daily frequency"
    if f in FREQ:
        return FREQ[f], None
    m = re.fullmatch(r"(\d+)\s*(x|times)?\s*(a day|daily|/day|per day)?", f)
    if m and m.group(1):
        n = int(m.group(1))
        if 1 <= n <= 24 and (m.group(2) or m.group(3)):
            return n, None
    m = re.fullmatch(r"every (\d+(\.\d+)?) ?(h|hr|hrs|hours)", f)
    if m and float(m.group(1)) > 0:
        return 24.0 / float(m.group(1)), None
    return None, f"frequency '{freq}' not recognised"


def normalize_candidate(raw, patient=None):
    """raw: dict (CandidateIn fields). Returns normalized dict with `issues` and `complete`."""
    patient = patient or {}
    issues = []

    def issue(field, problem):
        issues.append({"field": field, "problem": problem})

    ing = normalize_ingredient(raw.get("active_ingredient")) or normalize_ingredient(raw.get("medication_name"))
    if not ing:
        issue("active_ingredient", "medication identity could not be determined")
    route_raw = (raw.get("route") or "").strip().lower()
    route = ROUTES.get(route_raw)
    if not route_raw:
        issue("route", "route missing")
    elif not route:
        issue("route", f"route '{raw.get('route')}' not recognised")

    dose, unit = raw.get("dose_value"), (raw.get("dose_unit") or "").strip().lower()
    single_mg = None
    if dose is None or dose <= 0:
        issue("dose_value", "dose missing or non-positive")
    elif not unit:
        issue("dose_unit", "dose unit missing")
    elif unit in MASS:
        single_mg = dose * MASS[unit]
    elif unit in COUNT_UNITS:
        sv, su = raw.get("strength_value"), (raw.get("strength_unit") or "").strip().lower()
        if sv and su in MASS:
            single_mg = dose * sv * MASS[su]
        else:
            issue("strength_value", f"dose given in '{unit}' but tablet strength/unit is missing or ambiguous; not converting")
    elif unit in ("mg/kg", "mcg/kg", "g/kg"):
        w = patient.get("weight_kg")
        if w:
            single_mg = dose * w * MASS[unit.split("/")[0]]
        else:
            issue("weight_kg", "weight-based dose requires patient weight, which is missing")
    else:
        issue("dose_unit", f"dose unit '{raw.get('dose_unit')}' cannot be safely converted to mg")

    freq, fproblem = parse_frequency(raw.get("frequency"))
    if fproblem:
        issue("frequency", fproblem)
    daily = single_mg * freq if (single_mg is not None and freq is not None) else None
    td = raw.get("total_daily_dose_mg")
    if daily is not None and td not in (None, 0) and abs(td - daily) > 0.01 * daily:
        issue("total_daily_dose_mg", f"stated total daily dose ({td} mg) disagrees with dose × frequency ({daily:g} mg); using computed value")
    dur = raw.get("duration_days")
    if dur is not None and dur <= 0:
        issue("duration_days", "duration must be positive")
        dur = None
    return {
        "medication_name": raw.get("medication_name"), "ingredient": ing, "route": route,
        "single_dose_mg": single_mg, "frequency_per_day": freq, "daily_dose_mg": daily, "duration_days": dur,
        "is_new_start": raw.get("is_new_start"), "replaces_current": bool(raw.get("replaces_current_medication")),
        "issues": issues,
        # the `total_daily_dose_mg` mismatch is informational; other issues make the proposal incomplete
        "complete": not any(i["field"] != "total_daily_dose_mg" for i in issues),
    }
