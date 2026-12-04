"""Therapeutic Planner Agent: proposes a structured CANDIDATE only. It never prescribes or verifies."""
import json

from pydantic import ValidationError

from ..schemas import CandidateIn
from ..services import llm_service
from . import crew

SYSTEM = ("You are a treatment-planning assistant in a research prototype. You propose ONE structured CANDIDATE medication for "
          "clinician review. You never prescribe, authorise or declare a candidate safe; a separate deterministic verifier decides. "
          "Use only the case data given. Do not invent medications to fill a form: if no appropriate candidate exists, answer "
          '{"no_candidate": true, "reason": "..."}. Respond with ONE JSON object only.')

SCHEMA = """Candidate JSON keys: {"medication_name": str, "active_ingredient": str, "strength_value": number|null, "strength_unit": str|null,
"dose_value": number, "dose_unit": "mg|g|mcg|tablets|mg/kg", "route": "oral|iv|im|sc|...", "frequency": "e.g. BID, q8h, once daily",
"duration_days": number|null, "total_daily_dose_mg": number|null, "reason": str, "source_references": [str],
"uncertainty": str, "is_new_start": true|false, "replaces_current_medication": true|false}"""


class PlannerNoCandidate(Exception):
    pass


def _context_text(ctx, report):
    labs = ", ".join(f"{k}={e['value']} {e['unit']}" for k, e in (ctx.get("labs") or {}).items()) or "none"
    meds = ", ".join(f"{m.get('ingredient') or m.get('name')} {m.get('dose_value') or ''}{m.get('dose_unit') or ''} {m.get('frequency') or ''}" for m in ctx.get("medications") or []) or "none/unknown"
    alg = ", ".join(a.get("substance", "") for a in ctx.get("allergies") or []) or f"none recorded (status: {ctx.get('allergy_status')})"
    alts = "; ".join(a["text"] if isinstance(a, dict) else str(a) for a in (report or {}).get("synthesis", {}).get("alternatives", [])[:4]) or "none"
    syn = (report or {}).get("synthesis", {})
    return (f"Age {ctx.get('age')}, weight {ctx.get('weight_kg') or 'MISSING'} kg. Working diagnosis: {ctx.get('working_diagnosis')}. "
            f"Diagnostic review verdict: {syn.get('verdict')}; alternatives raised: {alts}. Overall urgency: {syn.get('overall_urgency_label')}.\n"
            f"Labs: {labs}. Hepatic impairment: {ctx.get('hepatic_impairment')}. Current medications: {meds}. Allergies: {alg}.")


async def propose(ctx, report, intent, previous=None, failure_text=None):
    prompt = f"CASE\n{_context_text(ctx, report)}\n\nCLINICIAN TREATMENT INTENT: {intent}\n\n{SCHEMA}\n"
    if previous:
        prompt += (f"\nYour previous candidate FAILED formal verification.\nPrevious candidate: {json.dumps(previous)}\nFailed constraints:\n{failure_text}\n"
                   "Revise ONLY dose, frequency, duration or route of the SAME medication so that every failed constraint is satisfied. "
                   "Do not substitute a different medication, and do not comment on the verifier. If it cannot be satisfied, "
                   'answer {"no_candidate": true, "reason": "..."}.')
    for attempt in (1, 2):
        text, _m = await crew.generate("Therapeutic Planner", "Propose a structured candidate medication for clinician review.", SYSTEM, prompt)
        try:
            raw = llm_service.extract_json(text)
            if raw.get("no_candidate"):
                raise PlannerNoCandidate(str(raw.get("reason") or "The planner proposed no candidate."))
            cand = CandidateIn(**{k: v for k, v in raw.items() if k in CandidateIn.model_fields and k not in ("source",)})
            out = cand.model_dump()
            out["source"] = "ai_planner"
            return out
        except PlannerNoCandidate:
            raise
        except (llm_service.LLMMalformed, ValidationError, TypeError) as exc:
            if attempt == 2:
                raise llm_service.LLMMalformed(f"Planner returned a malformed candidate twice ({str(exc)[:120]})")
