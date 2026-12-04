"""Experimental information-gain ranking: IG(T) = H(D|E) - E_r[H(D|E,r)];  U = IG + a*C - b*R - g*K.
All likelihoods come from clinical_rules/investigation_model.json and are ILLUSTRATIVE PLACEHOLDERS."""
import json
import math

from ..config import settings

CATEGORY_KEYWORDS = {
    "cardiac": ["cardi", "coronary", "myocard", "infarct", "acs", "angina", "arrhythm", "pericard", "aortic", "heart", "pulmonary embol"],
    "metabolic_renal": ["metabol", "renal", "kidney", "lactic", "acidosis", "electrolyte", "toxic", "uremi", "hyperkal", "ketoacid", "metformin"],
    "infectious": ["infect", "sepsis", "septic", "pneumon", "bacter", "viral", "inflamm", "pancreat"],
    "gastrointestinal": ["gastr", "ulcer", "reflux", "gerd", "dyspep", "peptic", "biliary", "cholecyst", "hepat"],
}


def _model():
    with open(settings.rules_dir / "investigation_model.json", encoding="utf-8") as f:
        return json.load(f)


def categorize(text):
    t = (text or "").lower()
    for cat, kws in CATEGORY_KEYWORDS.items():
        if any(k in t for k in kws):
            return cat
    return "other"


def entropy(ps):
    return -sum(p * math.log2(p) for p in ps if p > 0)


def rank_investigations(working_dx, alternatives, ctx, suggested_by_agents=()):
    model = _model()
    hyps = [{"hypothesis": working_dx or "Working diagnosis", "category": categorize(working_dx), "role": "working diagnosis"}]
    for a in alternatives[:6]:
        hyps.append({"hypothesis": a, "category": categorize(a), "role": "alternative"})
    prior = [1.0 / len(hyps)] * len(hyps)  # ASSUMED uniform prior
    h0 = entropy(prior)
    done = {i["name"].lower(): i["status"] for i in ctx.get("investigations") or []}
    labs = ctx.get("labs") or {}
    ranked, unranked = [], []
    a_, b_, g_ = settings.ig_alpha, settings.ig_beta, settings.ig_gamma
    for t in model["tests"]:
        already = any(al in k and st == "available" for k, st in done.items() for al in t["aliases"]) or any(al in labs for al in t["aliases"])
        if already:
            continue
        lik = [t["positive_given"].get(h["category"], t["positive_given"]["other"]) for h in hyps]
        p_pos = sum(p * l for p, l in zip(prior, lik))
        exp_h = 0.0
        for outcome_p, ls in ((p_pos, lik), (1 - p_pos, [1 - l for l in lik])):
            if outcome_p <= 0:
                continue
            post = [p * l for p, l in zip(prior, ls)]
            z = sum(post)
            exp_h += outcome_p * entropy([x / z for x in post])
        ig = h0 - exp_h
        u = ig + a_ * t["clinical_relevance"] - b_ * t["patient_risk"] - g_ * t["cost"]
        gap = [k for k, v in done.items() if v != "available" and any(al in k for al in t["aliases"])]
        ranked.append({"test": t["name"], "information_gain_bits": round(ig, 4), "utility": round(u, 4),
                       "clinical_relevance": t["clinical_relevance"], "patient_risk": t["patient_risk"], "cost": t["cost"],
                       "evidence_gap_addressed": ("Explicitly marked not available in the case: " + ", ".join(gap)) if gap else "Not yet documented for this case",
                       "why": f"Result probabilities differ across the {len(hyps)} hypotheses under consideration (assumed placeholder likelihoods), so the outcome would shift the differential.",
                       "limitations": "Assumed likelihoods and uniform prior; not validated; ignores test timing, availability and the patient's clinical trajectory."})
    ranked.sort(key=lambda r: -r["utility"])
    known = {al for t in model["tests"] for al in t["aliases"]} | {t["name"].lower() for t in model["tests"]}
    for s in suggested_by_agents:
        if not any(k in s.lower() for k in known):
            unranked.append(s)
    return {"experimental": True, "disclaimer": model["disclaimer"], "hypotheses": hyps, "prior_entropy_bits": round(h0, 4),
            "weights": {"alpha": a_, "beta": b_, "gamma": g_}, "ranking": ranked,
            "unranked_agent_suggestions": unranked,
            "override_note": "Clinical urgency and emergency escalation override this ranking. Recommendations are for clinician consideration only; no test is ordered automatically."}
