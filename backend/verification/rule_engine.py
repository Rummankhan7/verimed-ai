"""Deterministic, LLM-independent clinical rule engine.

Loads versioned, sourced rules from clinical_rules/*.json, selects the ones applicable to a candidate
medication, gathers the patient/candidate parameters ("facts"), and reports what is missing.
Translation of rules into Z3 constraints happens in z3_verifier.py."""
import json

from ..config import settings

OPS = {"<", "<=", ">", ">=", "==", "!="}
CONSTRAINT_TYPES = {"absolute_contraindication", "high_risk_interaction", "warning_requiring_review",
                    "monitoring_requirement", "context_dependent_restriction", "dose_limit", "route_restriction"}
REQUIRED = ["rule_id", "constraint_type", "severity", "description", "source", "rule_version", "effective_date",
            "jurisdiction", "population", "enforcement", "kind"]
FILES = ["renal_rules.json", "dose_rules.json", "interaction_rules.json", "allergy_rules.json"]


class RuleError(Exception):
    pass


_cache = {}


def _merge(defaults, rule):
    return {**defaults, **rule}


def _check(rule, fname):
    missing = [k for k in REQUIRED if k not in rule]
    if missing:
        raise RuleError(f"{fname}: rule {rule.get('rule_id')} missing {missing}")
    if rule["constraint_type"] not in CONSTRAINT_TYPES:
        raise RuleError(f"{fname}: {rule['rule_id']} has unknown constraint_type {rule['constraint_type']}")
    if rule["enforcement"] not in ("hard", "soft"):
        raise RuleError(f"{fname}: {rule['rule_id']} enforcement must be hard|soft")
    for c in rule.get("applies_if", []) + rule.get("must_hold", []):
        if c.get("op") not in OPS or "param" not in c or "value" not in c:
            raise RuleError(f"{fname}: {rule['rule_id']} has malformed condition {c}")
    if not rule["source"].get("title"):
        raise RuleError(f"{fname}: {rule['rule_id']} has no source")


def load_rule_set(force=False):
    if _cache and not force:
        return _cache
    rs = {"files": {}, "numeric": [], "duplicate": None, "interactions": [], "allergy": None}
    for fname in FILES:
        data = json.loads((settings.rules_dir / fname).read_text(encoding="utf-8"))
        d = data.get("defaults", {})
        rs["files"][fname] = data.get("file_version")
        if fname == "allergy_rules.json":
            ex, cl = _merge(d, {**data["exact_rule"], "kind": "allergy"}), _merge(d, {**data["class_rule"], "kind": "allergy"})
            _check(ex, fname), _check(cl, fname)
            rs["allergy"] = {"exact": ex, "class": cl, "classes": data["classes"]}
            continue
        for r in data["rules"]:
            r = _merge(d, r)
            r.setdefault("applies_if", [])
            r.setdefault("must_hold", [])
            _check(r, fname)
            if r["kind"] == "numeric":
                rs["numeric"].append(r)
            elif r["kind"] == "duplicate":
                rs["duplicate"] = r
            elif r["kind"] == "interaction":
                rs["interactions"].append(r)
    rs["version"] = "+".join(f"{k.split('_')[0]}-{v}" for k, v in rs["files"].items())
    ids = [r["rule_id"] for r in all_rules(rs)]
    if len(ids) != len(set(ids)):
        raise RuleError("duplicate rule_id values in rule files")
    _cache.clear()
    _cache.update(rs)
    return _cache


def all_rules(rs=None):
    rs = rs or load_rule_set()
    out = list(rs["numeric"]) + list(rs["interactions"])
    if rs["duplicate"]:
        out.append(rs["duplicate"])
    out += [rs["allergy"]["exact"], rs["allergy"]["class"]]
    return out


def rule_summary(r):
    keys = ["rule_id", "ingredient", "ingredients", "kind", "constraint_type", "severity", "enforcement", "description",
            "applies_if", "must_hold", "jurisdiction", "population", "source", "rule_version", "effective_date",
            "last_review_date", "review_status"]
    return {k: r.get(k) for k in keys if k in r}


def _latest_lab(ctx, key):
    e = (ctx.get("labs") or {}).get(key)
    if not e or e.get("state") in ("invalid", "conflicting"):
        return None
    return e["value"]


def _params_of(rule):
    return sorted({c["param"] for c in rule.get("applies_if", []) + rule.get("must_hold", [])})


def build_plan(cand, ctx):
    """cand: normalized candidate (medication_parser). ctx: validated context (context_validator).
    Returns the plan consumed by z3_verifier.verify_plan."""
    rs = load_rule_set()
    ing = cand.get("ingredient")
    missing, skipped, coverage_gaps, rules = [], [], [], []

    def need(item, reason, rule_id=None):
        if not any(m["item"] == item for m in missing):
            missing.append({"item": item, "reason": reason, "needed_by": [rule_id] if rule_id else []})
        elif rule_id:
            for m in missing:
                if m["item"] == item and rule_id not in m["needed_by"]:
                    m["needed_by"].append(rule_id)

    for i in cand.get("issues", []):
        if i["field"] != "total_daily_dose_mg":
            need("candidate." + i["field"], i["problem"])

    meds_status = ctx.get("medication_status", "unknown")
    current = [m for m in ctx.get("medications", [])]
    if cand.get("replaces_current"):
        current = [m for m in current if m.get("ingredient") != ing]
    others = {m["ingredient"] for m in current if m.get("ingredient")}
    meds_known = meds_status in ("none_taking", "listed") and not ctx.get("unidentified_medications")
    if meds_status == "unknown":
        need("current medication list", "status not declared; duplicates and interactions cannot be checked")
    elif ctx.get("unidentified_medications"):
        need("current medication ingredients", "could not identify active ingredient for: " + ", ".join(ctx["unidentified_medications"]))

    params = {
        "route": cand.get("route"), "daily_dose_mg": cand.get("daily_dose_mg"), "single_dose_mg": cand.get("single_dose_mg"),
        "frequency_per_day": cand.get("frequency_per_day"), "duration_days": cand.get("duration_days"),
        "is_new_start": cand.get("is_new_start"), "age": ctx.get("age"), "weight_kg": ctx.get("weight_kg"),
        "egfr": _latest_lab(ctx, "egfr"), "creatinine": _latest_lab(ctx, "creatinine"),
        "hepatic_impairment": ctx.get("hepatic_impairment"),
    }
    labels = {"egfr": "eGFR (lab)", "creatinine": "Creatinine (lab)", "age": "Age", "weight_kg": "Weight",
              "hepatic_impairment": "Hepatic impairment status", "is_new_start": "Whether this is a new start (candidate field)",
              "route": "Route", "daily_dose_mg": "Total daily dose", "single_dose_mg": "Single dose",
              "frequency_per_day": "Frequency", "duration_days": "Duration"}

    # ---- drug-specific numeric rules
    nums = [r for r in rs["numeric"] if r.get("ingredient") == ing]
    if ing and not any(r["constraint_type"] == "dose_limit" for r in nums):
        coverage_gaps.append(f"No dose, renal or hepatic rules are encoded for '{ing}'. This prototype cannot verify its dosing.")
    for r in nums:
        req = _params_of(r)
        unknown = [p for p in req if params.get(p) is None]
        if unknown:
            skipped.append({"rule_id": r["rule_id"], "reason": "missing patient/candidate data: " + ", ".join(unknown),
                            "missing_params": unknown, "policy": r["missing_policy"]})
            if r["missing_policy"] == "fail_closed":
                for p in unknown:
                    need(labels.get(p, p), "required to evaluate rule", r["rule_id"])
            continue
        rules.append({**r, "params_required": req})

    # ---- duplicate active ingredient
    if rs["duplicate"]:
        r = rs["duplicate"]
        params["duplicate_active_ingredient"] = (ing in others) if (meds_known and ing) else None
        rr = {**r, "ingredient": ing, "applies_if": [], "must_hold": [{"param": "duplicate_active_ingredient", "op": "==", "value": False}]}
        rr["params_required"] = ["duplicate_active_ingredient"]
        if params["duplicate_active_ingredient"] is None:
            skipped.append({"rule_id": r["rule_id"], "reason": "current medication list unknown or unidentified",
                            "missing_params": ["current medications"], "policy": "fail_closed"})
        else:
            rules.append(rr)

    # ---- interactions
    for r in rs["interactions"]:
        if ing not in r["ingredients"]:
            continue
        pname = "pair_present__" + r["rule_id"]
        others_needed = [i for i in r["ingredients"] if i != ing]
        if not meds_known:
            params[pname] = None
            skipped.append({"rule_id": r["rule_id"], "reason": "current medication list unknown or unidentified",
                            "missing_params": ["current medications"], "policy": "fail_closed"})
            continue
        params[pname] = all(o in others for o in others_needed)
        rr = {**r, "ingredient": ing, "applies_if": [], "must_hold": [{"param": pname, "op": "==", "value": False}],
              "params_required": [pname]}
        rules.append(rr)

    # ---- allergies
    al = rs["allergy"]
    status = ctx.get("allergy_status", "unknown")
    if status == "unknown":
        need("Allergy status", "not declared; allergy rules cannot be evaluated", al["exact"]["rule_id"])
        skipped.append({"rule_id": al["exact"]["rule_id"], "reason": "allergy status unknown", "missing_params": ["allergy status"], "policy": "fail_closed"})
        skipped.append({"rule_id": al["class"]["rule_id"], "reason": "allergy status unknown", "missing_params": ["allergy status"], "policy": "fail_closed"})
    elif status == "known" and not ctx.get("allergies"):
        need("Allergy list", "status 'known' but no allergen listed")
    elif ing:
        allergens = [a.get("ingredient") for a in ctx.get("allergies", []) if a.get("ingredient")]
        exact = ing in allergens
        cls_hit = None
        if not exact:
            for c in al["classes"]:
                if ing in c["members"] and any(a in c["members"] or a == c["class_id"] or c["class_id"].rstrip("s") in a for a in allergens):
                    cls_hit = c["class_id"]
                    break
        params["allergy_exact_match"], params["allergy_class_match"] = exact, cls_hit is not None
        rules.append({**al["exact"], "ingredient": ing, "applies_if": [], "params_required": ["allergy_exact_match"],
                      "must_hold": [{"param": "allergy_exact_match", "op": "==", "value": False}]})
        rules.append({**al["class"], "ingredient": ing, "applies_if": [], "params_required": ["allergy_class_match"],
                      "must_hold": [{"param": "allergy_class_match", "op": "==", "value": False}],
                      "description": al["class"]["description"] + (f" (class: {cls_hit})" if cls_hit else "")})

    return {"candidate": cand, "params": params, "rules": rules, "skipped": skipped, "missing_information": missing,
            "coverage_gaps": coverage_gaps, "rule_set_version": rs["version"], "rule_set_files": rs["files"],
            "data_quality_warnings": [f"{k} is stale: {v['detail']}" for k, v in (ctx.get("labs") or {}).items() if v.get("state") == "stale"]}
