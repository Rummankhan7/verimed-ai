"""LLM client, JSON handling, schema validation and agent-failure isolation (uses the mock Ollama fixture)."""
import asyncio

import pytest

from backend.services import llm_service as llm


def test_extract_json_variants():
    assert llm.extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert llm.extract_json('Sure! {"a": [1, 2]} thanks') == {"a": [1, 2]}
    assert llm.extract_json('{"a": "trunc", "b": [1, 2') == {"a": "trunc", "b": [1, 2]}   # truncated output repaired
    with pytest.raises(llm.LLMMalformed):
        llm.extract_json("no json here")


def test_model_status_and_chat_against_mock(mock_llm):
    ms = llm.model_status()
    assert ms["ollama_reachable"] and ms["model_available"]
    text, meta = asyncio.run(llm.chat([{"role": "user", "content": "ROLE: Cardiology Skeptic"}]))
    assert llm.extract_json(text)["specialty"] == "Cardiology"


def test_unreachable_ollama_is_reported_not_faked(mock_llm):
    from backend.config import settings
    old = settings.ollama_url
    settings.ollama_url = "http://127.0.0.1:1"
    try:
        with pytest.raises(llm.LLMUnavailable):
            asyncio.run(llm.chat([{"role": "user", "content": "x"}]))
        assert llm.model_status()["ollama_reachable"] is False
    finally:
        settings.ollama_url = old


def test_agent_schema_coerces_and_rejects_bad_urgency():
    from backend.schemas import AgentFinding
    f = AgentFinding(**{"supporting_evidence": "one string", "urgency": "High concern", "observed_facts": None})
    assert f.supporting_evidence == ["one string"] and f.urgency == "high" and f.observed_facts == []
    assert AgentFinding(urgency="catastrophic").urgency == "insufficient_information"


def test_one_failing_agent_does_not_erase_others(mock_llm, memory_db):
    from backend.agents import specialists
    from backend.clinical.context_validator import validate_case
    from backend.workflows.events import bus
    v = validate_case({"patient_id": "T", "age": 58, "presenting_complaint": "x", "working_diagnosis": "y", "vitals": {}})
    mock_llm.fail_roles = {"Infectious"}
    try:
        res = asyncio.run(_run_all(v, bus, specialists))
    finally:
        mock_llm.fail_roles = set()
    by = {r["key"]: r for r in res}
    assert by["cardiology"]["status"] == "completed" and by["toxmetabolic"]["status"] == "completed"
    assert by["infectious"]["status"] == "failed" and by["infectious"]["finding"] is None and by["infectious"]["error"]


async def _run_all(v, bus, specialists):
    return await asyncio.gather(*[specialists.run_specialist(s, v["context"], v, "case_x", bus, "direct") for s in specialists.SPECIALISTS])


def test_agents_start_simultaneously(mock_llm, memory_db):
    """All three emit 'initializing' before any of them finishes (activation is parallel, not sequential)."""
    from backend.agents import specialists
    from backend.clinical.context_validator import validate_case
    from backend.workflows.events import EventBus
    bus = EventBus()
    v = validate_case({"patient_id": "T", "age": 58, "presenting_complaint": "x", "working_diagnosis": "y", "vitals": {}})
    asyncio.run(_run_all(v, bus, specialists))
    evs = [e for e in bus.get("case_x", "diagnostic") if e["type"] == "agent_status"]
    first_done = next(i for i, e in enumerate(evs) if e["status"] == "completed")
    assert {e["agent"] for e in evs[:first_done] if e["status"] == "initializing"} == {"cardiology", "toxmetabolic", "infectious"}
