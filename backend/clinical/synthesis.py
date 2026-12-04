"""Deterministic diagnostic synthesis + configured urgency rules. No LLM is involved here, so the
safety/escalation logic never depends on model output."""
import re

LEVELS = ["insufficient_information", "low", "moderate", "high", "critical"]
LABEL = {"critical": "Critical concern", "high": "High concern", "moderate": "Moderate concern",
         "low": "Low concern", "insufficient_information": "Insufficient information"}
STOP = set("the a an of and or to in on with for is are was were be by at as it its this that from no not".split())


def level_index(u):
    return LEVELS.index(u) if u in LEVELS else 0


def _has(text_items, pattern):
    return any(re.search(pattern, t or "", re.I) for t in text_items)


def urgency_rules(ctx):
    """Configured screening rules (editable constants). They flag the NEED FOR PROMPT CLINICIAN ASSESSMENT;
    they are not diagnoses and are not validated triage criteria."""
    v = ctx.get("vitals") or {}
    hr, sbp, spo2, temp = v.get("heart_rate"), v.get("systolic_bp"), v.get("spo2"), v.get("temperature_c")
    texts = list(ctx.get("symptoms") or []) + [ctx.get("presenting_complaint") or "", ctx.get("clinical_notes") or ""]
    diaphoresis = _has(texts, r"diaphore|sweat")
    discomfort = _has(texts, r"chest|epigastr|abdom|pain|discomfort|pressure")
    inv = {i["name"].lower(): i["status"] for i in ctx.get("investigations") or []}
    ecg_missing = inv.get("ecg", "not_available") != "available"
    trop_missing = (inv.get("serial hs-troponin", inv.get("troponin", "not_available")) != "available") and "troponin" not in (ctx.get("labs") or {})
    shock = (hr / sbp) if (hr and sbp) else None
    egfr = ((ctx.get("labs") or {}).get("egfr") or {}).get("value")
    on_met = any(m.get("ingredient") == "metformin" for m in ctx.get("medications") or [])
    age = ctx.get("age") or 0
    rules = [
        ("URG-COMBO-001", "SBP ≤ 100 mmHg with HR > 100 bpm and diaphoresis (qSOFA-style hemodynamic screening)", "critical",
         bool(sbp is not None and hr is not None and sbp <= 100 and hr > 100 and diaphoresis)),
        ("URG-HEMO-001", "Shock index (HR/SBP) ≥ 1.0", "high", bool(shock is not None and shock >= 1.0)),
        ("URG-BP-001", "Systolic BP < 90 mmHg", "high", bool(sbp is not None and sbp < 90)),
        ("URG-BP-002", "Systolic BP < 80 mmHg", "critical", bool(sbp is not None and sbp < 80)),
        ("URG-SPO2-001", "SpO₂ < 92 %", "high", bool(spo2 is not None and spo2 < 92)),
        ("URG-SPO2-002", "SpO₂ < 88 %", "critical", bool(spo2 is not None and spo2 < 88)),
        ("URG-HR-001", "Heart rate > 130 or < 40 bpm", "high", bool(hr is not None and (hr > 130 or hr < 40))),
        ("URG-TEMP-001", "Temperature ≥ 39.5 °C or < 35 °C", "high", bool(temp is not None and (temp >= 39.5 or temp < 35))),
        ("URG-CARD-001", "Chest/epigastric/abdominal discomfort with diaphoresis, age ≥ 40, and ECG or troponin not available (cardiac cause not yet assessable)", "high",
         bool(discomfort and diaphoresis and age >= 40 and (ecg_missing or trop_missing))),
        ("URG-RENAL-001", "eGFR < 45 mL/min/1.73 m² in a patient taking metformin (medication review needed)", "moderate",
         bool(egfr is not None and egfr < 45 and on_met)),
    ]
    triggered = [{"rule_id": r, "description": d, "level": lvl} for r, d, lvl, hit in rules if hit]
    level = "insufficient_information"
    for t in triggered:
        if level_index(t["level"]) > level_index(level):
            level = t["level"]
    if not triggered and (hr is not None or sbp is not None):
        level = "low"
    return {"level": level, "label": LABEL[level], "triggered": triggered,
            "features": {"shock_index": round(shock, 2) if shock else None, "diaphoresis": diaphoresis,
                         "ecg_missing": ecg_missing, "troponin_missing": trop_missing}}


def _tokens(t):
    return {w for w in re.findall(r"[a-z0-9]+", (t or "").lower()) if w not in STOP and len(w) > 1}


def _sim(a, b):
    ta, tb = _tokens(a), _tokens(b)
    return len(ta & tb) / max(1, len(ta | tb))


def _merge(items_by_agent, thr=0.6):
    """items_by_agent: list of (agent_name, text). Returns [{text, agents}] with near-duplicates merged."""
    out = []
    for agent, text in items_by_agent:
        text = (text or "").strip()
        if not text:
            continue
        for o in out:
            if _sim(o["text"], text) >= thr:
                if agent not in o["agents"]:
                    o["agents"].append(agent)
                break
        else:
            out.append({"text": text, "agents": [agent]})
    return out


def _numbers(s):
    return set(re.findall(r"\d+(?:\.\d+)?", s or ""))


def grounding_check(findings, ctx):
    """Flag observed facts that contain numbers that do not appear anywhere in the case data."""
    case_nums = _numbers(str(ctx))
    flagged = []
    for name, f in findings:
        for fact in f.get("observed_facts", []):
            bad = sorted(n for n in _numbers(fact) if n not in case_nums)
            if bad:
                flagged.append({"agent": name, "fact": fact, "unmatched_numbers": bad})
    return flagged


def synthesize(ctx, validation, agent_results, rule_urgency):
    done = [r for r in agent_results if r["status"] == "completed" and r.get("finding")]
    failed = [{"agent": r["name"], "status": r["status"], "error": r.get("error")} for r in agent_results if r["status"] != "completed"]
    pairs = lambda key: [(r["name"], x) for r in done for x in r["finding"].get(key, [])]  # noqa: E731
    alternatives = _merge(pairs("candidate_alternative_explanations"))
    supporting, contradictory = _merge(pairs("supporting_evidence")), _merge(pairs("contradictory_evidence"))
    missing_agent = _merge(pairs("missing_evidence"))
    investigations = _merge(pairs("suggested_investigations"))
    inferences = _merge(pairs("inferences"))
    facts = _merge(pairs("observed_facts"))
    overlaps = [x for x in alternatives + contradictory + missing_agent if len(x["agents"]) > 1]
    disagreements = []
    urg = {r["name"]: r["finding"]["urgency"] for r in done}
    if urg and max(level_index(u) for u in urg.values()) - min(level_index(u) for u in urg.values()) >= 2:
        disagreements.append({"type": "urgency", "detail": "Specialists differ by two or more urgency levels: " + ", ".join(f"{k}: {LABEL[v]}" for k, v in urg.items())})
    for s in supporting:
        for c in contradictory:
            if _sim(s["text"], c["text"]) >= 0.6 and set(s["agents"]) != set(c["agents"]):
                disagreements.append({"type": "evidence", "detail": f"Evidence cited as supporting by {', '.join(s['agents'])} is cited as contradictory by {', '.join(c['agents'])}: {s['text']}"})
    case_missing = [f"{f['label']}: {f['detail'] or 'missing'}" for f in validation["fields"] if f["state"] == "missing" and f["group"] in ("Investigations", "Labs", "Vitals", "Allergies", "Medications")]
    case_stale = [f"{f['label']}: {f['detail']}" for f in validation["fields"] if f["state"] in ("stale", "conflicting")]
    urgent_alts = []
    for r in done:
        if level_index(r["finding"]["urgency"]) >= level_index("high"):
            for a in r["finding"]["candidate_alternative_explanations"]:
                urgent_alts.append({"alternative": a, "agent": r["name"], "urgency": r["finding"]["urgency"]})
    overall = rule_urgency["level"]
    basis = [f"configured rule {t['rule_id']}" for t in rule_urgency["triggered"]]
    for r in done:
        u = r["finding"]["urgency"]
        if level_index(u) > level_index(overall):
            overall = u
        if level_index(u) >= level_index("high"):
            basis.append(f"{r['name']} flagged {LABEL[u].lower()} (model-generated, unverified)")
    # verdict on the working diagnosis (ordinary Python logic, transparent)
    red_flag_gap = rule_urgency["features"]["ecg_missing"] or rule_urgency["features"]["troponin_missing"]
    n_contra, n_missing = len(contradictory), len(missing_agent) + len(case_missing)
    if not done:
        verdict, why = "unresolved", "No specialist agent completed, so the working diagnosis could not be examined."
    elif rule_urgency["triggered"] and red_flag_gap and (n_contra or alternatives):
        verdict, why = "unresolved", "Dangerous alternatives were raised and key investigations are missing; the available information cannot resolve the differential."
    elif n_contra:
        verdict, why = "challenged", "At least one specialist cited contradictory evidence against the working diagnosis."
    elif n_missing:
        verdict, why = "unresolved", "No contradiction was cited, but important information is missing."
    else:
        verdict, why = "supported", "No contradictory evidence or missing information was identified by the agents that completed."
    return {
        "working_diagnosis": ctx.get("working_diagnosis"),
        "verdict": verdict, "verdict_explanation": why + " A plausible alternative does not prove the working diagnosis false, and this report does not replace it.",
        "agents_completed": [r["name"] for r in done], "agents_failed": failed,
        "alternatives": alternatives, "supporting_evidence": supporting, "contradictory_evidence": contradictory,
        "observed_facts": facts, "inferences": inferences, "missing_from_agents": missing_agent,
        "missing_from_case": case_missing, "stale_or_conflicting": case_stale, "suggested_investigations": investigations,
        "overlaps": overlaps, "disagreements": disagreements, "potentially_urgent_alternatives": urgent_alts,
        "grounding_flags": grounding_check([(r["name"], r["finding"]) for r in done], ctx),
        "rule_based_urgency": rule_urgency,
        "agent_urgencies": urg, "overall_urgency": overall, "overall_urgency_label": LABEL[overall], "urgency_basis": basis,
        "source_references": _merge([(r["name"], s) for r in done for s in r["finding"].get("source_references", [])]),
        "notice": "Findings are AI-generated and unverified. Urgent clinician assessment must not be delayed for this analysis.",
    }
