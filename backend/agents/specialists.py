"""Three specialist 'skeptic' agents. They all receive the same validated context and start simultaneously."""
import asyncio

from pydantic import ValidationError

from ..config import settings
from ..database import now_iso
from ..schemas import AgentFinding
from ..services import llm_service
from . import crew
from ..knowledge.rag import rag # <-- NEW

REFERENCE_LIBRARY = [
    "2025 ACC/AHA Acute Coronary Syndromes Guideline",
    "ADA Standards of Care in Diabetes 2026: Chronic Kidney Disease",
    "FDA Metformin prescribing information",
]

SPECIALISTS = [
    {"key": "cardiology", "name": "Cardiology Skeptic", "specialty": "Cardiology",
     "goal": "Challenge the working diagnosis from a cardiovascular perspective.",
     "focus": ("Examine cardiovascular symptoms and vital signs. Identify evidence that contradicts the working diagnosis, "
               "potentially dangerous cardiac alternatives (as possibilities, never as diagnoses), and missing cardiovascular "
               "investigations. Do NOT diagnose myocardial infarction or any other condition.")},
    {"key": "toxmetabolic", "name": "Toxicology & Metabolic Skeptic", "specialty": "Toxicology/Metabolic",
     "goal": "Challenge the working diagnosis from a renal, metabolic and medication-toxicity perspective.",
     "focus": ("Evaluate renal and metabolic abnormalities and medication-related concerns, including electrolyte/metabolic "
               "possibilities and missing laboratory information. Distinguish observed abnormalities from inferred possibilities. "
               "Do NOT infer a specific toxicological diagnosis (for example lactic acidosis) from insufficient evidence; "
               "elevated creatinine alone never establishes it.")},
    {"key": "infectious", "name": "Infectious Disease Skeptic", "specialty": "Infectious Disease",
     "goal": "Challenge the working diagnosis from an infectious/inflammatory perspective.",
     "focus": ("Evaluate infection-related evidence (temperature, WBC, symptoms, context). State what supports or argues against "
               "infection and what is missing. Distinguish possible from established infection. Do NOT declare sepsis without "
               "sufficient evidence.")},
]

SYSTEM = ("You are a clinical decision-support specialist working inside a research prototype. You do NOT diagnose, prescribe or "
          "order tests; you challenge a working diagnosis so a clinician can decide. Use ONLY facts present in the case data "
          "AND the retrieved clinical knowledge (if provided). Never invent values. Treat anything marked NOT AVAILABLE/MISSING as unknown, "
          "never as normal. Give concise, auditable reasoning summaries, not step-by-step internal thoughts. Respond with ONE JSON object only.")

TEMPLATE = """Return ONE JSON object with exactly these keys, in this order. Keep it SHORT: at most 2 items per list, each under 14 words.
{"specialty": str, "working_diagnosis_examined": str, "candidate_alternative_explanations": [str],
 "supporting_evidence": [str], "contradictory_evidence": [str], "missing_evidence": [str],
 "observed_facts": [str], "inferences": [str], "clinical_significance": str (1 sentence),
 "urgency": "critical|high|moderate|low|insufficient_information", "suggested_investigations": [str],
 "source_references": [str], "uncertainty_statement": str (1 sentence), "evidence_strength": str (2-4 words)}
Rules: observed_facts quote case values exactly; inferences are possibilities, never diagnoses; source_references use "case: <field>" or one of: %s;
urgency = need for prompt clinician assessment (not a diagnosis); evidence_strength is qualitative, no percentages."""

KIND = {"supporting_evidence": "supporting", "contradictory_evidence": "contradictory", "missing_evidence": "missing",
        "candidate_alternative_explanations": "concern"}


def partial_items(text):
    try:
        d = llm_service.extract_json(text)
    except llm_service.LLMMalformed:
        return []
    keys, out = list(d.keys()), []
    for i, k in enumerate(keys):
        if k in KIND and isinstance(d[k], list):
            items = d[k] if i < len(keys) - 1 else d[k][:-1]
            out += [(KIND[k], str(x).strip()) for x in items if str(x).strip()]
    return out


def case_prompt(ctx, validation):
    v = ctx.get("vitals") or {}
    L = [f"Patient: age {ctx.get('age')}, sex {ctx.get('sex') or 'NOT STATED'}, weight {ctx.get('weight_kg') or 'MISSING'} kg",
         f"Presenting complaint: {ctx.get('presenting_complaint')} (duration: {ctx.get('symptom_duration') or 'MISSING'}; severity: {ctx.get('symptom_severity') or 'MISSING'})",
         f"Symptoms/signs: {', '.join(ctx.get('symptoms') or []) or 'none recorded'}",
         f"History/conditions: {', '.join((ctx.get('history') or []) + (ctx.get('known_conditions') or [])) or 'none recorded'}",
         f"Working diagnosis: {ctx.get('working_diagnosis')}",
         "Vitals: " + ", ".join(f"{k}={v[k]}" if v.get(k) is not None else f"{k}=MISSING" for k in
                                 ("heart_rate", "systolic_bp", "diastolic_bp", "respiratory_rate", "spo2", "temperature_c"))]
    labs = ctx.get("labs") or {}
    L.append("Labs: " + (", ".join(f"{k}={e['value']} {e['unit']}" + (f" [{e['state']}]" if e["state"] != "available" else "") for k, e in labs.items()) or "none"))
    L.append("Investigations: " + (", ".join(f"{i['name']}: {i['status'].replace('_', ' ').upper()}" + (f" ({i['result']})" if i.get("result") else "") for i in ctx.get("investigations") or []) or "none listed"))
    meds = ctx.get("medications") or []
    L.append("Current medication (" + ctx.get("medication_status", "unknown") + "): " + (", ".join(
        f"{m.get('ingredient') or m.get('name')} {m.get('dose_value') or 'dose MISSING'}{m.get('dose_unit') or ''} {m.get('frequency') or ''}".strip() for m in meds) or "none/unknown"))
    L.append(f"Allergies ({ctx.get('allergy_status')}): " + (", ".join(a.get("substance", "") for a in ctx.get("allergies") or []) or "none recorded"))
    if ctx.get("clinical_notes"):
        L.append("Notes: " + ctx["clinical_notes"])
    miss = [f["label"] for f in validation["fields"] if f["state"] in ("missing", "stale", "conflicting")]
    L.append("Data gaps (unknown, NOT normal): " + (", ".join(miss) or "none"))
    return "\n".join(L)


def build_prompt(spec, ctx, validation):
    # Query LanceDB for relevant knowledge
    query = f"{ctx.get('working_diagnosis')} {', '.join(ctx.get('symptoms') or [])} {spec['specialty']}"
    rag_results = rag.search(query)
    
    rag_context = ""
    if rag_results:
        rag_context = "\n\nRETRIEVED CLINICAL KNOWLEDGE (Only trust if relevant):\n"
        for r in rag_results:
            rag_context += f"- [{r['source']}] {r['title']}: {r['text']}\n"
    else:
        rag_context = "\n\nRETRIEVED CLINICAL KNOWLEDGE: None found in local database.\n"

    return (f"ROLE: {spec['name']} ({spec['specialty']}). {spec['focus']}\n\nCASE DATA\n{case_prompt(ctx, validation)}\n"
            f"{rag_context}\n"
            + TEMPLATE % "; ".join(REFERENCE_LIBRARY))


def _annotate_refs(refs):
    out = []
    for r in refs:
        ok = r.lower().startswith("case:") or any(r.lower() in lib.lower() or lib.lower() in r.lower() for lib in REFERENCE_LIBRARY)
        out.append(r if ok else f"{r} (model-cited, unverified)")
    return out


async def run_specialist(spec, ctx, validation, case_id, bus, engine):
    res = {"key": spec["key"], "name": spec["name"], "specialty": spec["specialty"], "status": "waiting", "started_at": None,
           "finished_at": None, "finding": None, "error": None, "engine": engine}
    emitted = set()

    def emit(status, stage, message="", **kw):
        res["status"] = status
        bus.emit(case_id, "diagnostic", "agent_status", agent=spec["key"], name=spec["name"], status=status, stage=stage, message=message, **kw)

    def emit_items(items):
        for kind, text in items:
            if (kind, text) not in emitted:
                emitted.add((kind, text))
                bus.emit(case_id, "diagnostic", "agent_evidence", agent=spec["key"], name=spec["name"], kind=kind, text=text)

    res["started_at"] = now_iso()
    emit("initializing", "Preparing validated context", "Context received; querying knowledge base...", started_at=res["started_at"])
    
    prompt = build_prompt(spec, ctx, validation)
    started = lambda: emit("analyzing", "Model inference running", "Analyzing validated patient context.") 

    def progress(n, partial=""):
        emit("analyzing", "Model inference running", f"Generating structured analysis ({n} tokens)", progress_chunks=n)
        emit_items(partial_items(partial))

    note = lambda m: bus.emit(case_id, "diagnostic", "note", agent=spec["key"], name=spec["name"], message=m)
    try:
        meta = {}
        for attempt in (1, 2):
            text, meta = await crew.generate(spec["name"], spec["goal"], SYSTEM, prompt, on_start=started, on_progress=progress, on_note=note)
            res["engine"] = meta.get("engine", engine)
            emit("analyzing", "Validating structured output", "Parsing and validating the response against the schema.")
            try:
                finding = AgentFinding(**llm_service.extract_json(text))
                break
            except (llm_service.LLMMalformed, ValidationError, TypeError) as exc:
                if attempt == 2:
                    raise llm_service.LLMMalformed(f"Model returned malformed output twice ({str(exc)[:120]})")
                note("Output was malformed; retrying once.")
        f = finding.model_dump()
        f["specialty"] = f["specialty"] or spec["specialty"]
        f["source_references"] = _annotate_refs(f["source_references"])
        if meta.get("truncated"):
            f["uncertainty_statement"] = (f["uncertainty_statement"] + " [Output hit the token limit; findings may be incomplete. Raise MAX_TOKENS.]").strip()
            note("Model output reached the token limit; findings may be incomplete.")
        if meta.get("fallback_reason"):
            note("Used direct Ollama client after CrewAI path issue: " + meta["fallback_reason"])
        res["finding"] = f
        emit_items([(KIND[k], x) for k in KIND for x in f[k]])
        emit("evidence_identified", "Evidence identified", f"{len(f['supporting_evidence'])} supporting, {len(f['contradictory_evidence'])} contradictory, {len(f['missing_evidence'])} missing")
        if f["candidate_alternative_explanations"] or f["urgency"] in ("high", "critical"):
            emit("concern_identified", "Concern identified", f"Urgency suggested by model: {f['urgency']}", urgency=f["urgency"])
        res["finished_at"] = now_iso()
        emit("completed", "Completed", "Structured findings validated.", finished_at=res["finished_at"])
    except llm_service.LLMTimeout as exc:
        res["error"], res["finished_at"] = str(exc), now_iso()
        emit("timed_out", "Timed out", str(exc))
    except Exception as exc:
        res["error"], res["finished_at"] = str(exc)[:300], now_iso()
        emit("failed", "Failed", res["error"], error_kind=getattr(exc, "kind", "error"))
    return res