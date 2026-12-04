"""Generation layer shared by all agents.

* CrewAI path: every specialist/planner is a CrewAI Agent+Task+Crew, but inference goes through a custom
  CrewAI LLM (`OllamaBridge`) that calls the single shared local Ollama service in JSON mode. This avoids the
  OpenAI-compatible route's token waste and guarantees parseable output.
* Direct path: the same prompt through the Ollama client.
* If the CrewAI path fails for any reason (API mismatch, parse error, empty answer) the call transparently
  falls back to the direct client and the fallback is reported in the event feed. Nothing is ever simulated."""
import asyncio
import importlib.util
import os

from ..config import settings
from ..services import llm_service

for _k, _v in {"CREWAI_DISABLE_TELEMETRY": "true", "CREWAI_DISABLE_TRACKING": "true", "OTEL_SDK_DISABLED": "true",
               "CREWAI_TRACING_ENABLED": "false"}.items():
    os.environ.setdefault(_k, _v)


def crewai_installed():
    return importlib.util.find_spec("crewai") is not None


def resolve_engine():
    """Returns (engine, note). engine is 'crewai' or 'direct'."""
    want = settings.agent_engine
    if want == "direct":
        return "direct", "AGENT_ENGINE=direct: agents call the local Ollama service directly."
    if crewai_installed():
        return "crewai", "CrewAI Agents/Tasks/Crews orchestrate the agents; inference runs on the shared local Ollama model (JSON mode). Automatic direct fallback if a CrewAI call fails."
    if want == "crewai":
        return "direct", "AGENT_ENGINE=crewai requested but crewai is not installed: using the direct Ollama client."
    return "direct", "CrewAI not installed: using the direct Ollama client (pip install crewai to enable Crews)."


def _make_bridge_class():
    try:
        from crewai import BaseLLM
    except ImportError:
        from crewai.llms.base_llm import BaseLLM

    class OllamaBridge(BaseLLM):
        """Custom CrewAI LLM -> local Ollama /api/chat (JSON mode, streaming, partial-result callback)."""

        def __init__(self, model, on_token=None, max_tokens=None):
            super().__init__(model=model, temperature=settings.temperature)
            self._on_token, self._max_tokens, self._cached, self.meta = on_token, max_tokens, None, {}

        def call(self, messages, tools=None, callbacks=None, available_functions=None, from_task=None, from_agent=None, **kwargs):
            if self._cached is not None:  # CrewAI may loop; never pay for inference twice for one task
                return self._cached
            if isinstance(messages, str):
                messages = [{"role": "user", "content": messages}]
            msgs = [{"role": m.get("role", "user"), "content": m.get("content") if isinstance(m.get("content"), str) else str(m.get("content"))} for m in messages]
            text, count, reason = llm_service._stream_chat(msgs, True, self._max_tokens, self._on_token)
            self.meta = {"chunks": count, "truncated": reason == "length", "engine": "crewai"}
            # ReAct-style parsers expect a 'Final Answer:' marker; our consumer extracts the JSON either way.
            self._cached = "Thought: I now know the final answer\nFinal Answer: " + text
            return self._cached

        def supports_function_calling(self):
            return False

        def supports_stop_words(self):
            return False

        def get_context_window_size(self):
            return settings.num_ctx

    return OllamaBridge


async def run_crewai(role, goal, backstory, prompt, on_start=None, on_progress=None):
    from crewai import Agent, Crew, Task

    loop = asyncio.get_running_loop()
    holder = {}

    def _tok(n, partial):
        if on_progress:
            loop.call_soon_threadsafe(on_progress, n, partial)

    def _kick():
        llm = _make_bridge_class()(settings.model_name, on_token=_tok)
        holder["llm"] = llm
        agent = Agent(role=role, goal=goal, backstory=backstory, llm=llm, allow_delegation=False, verbose=False, max_iter=3)
        task = Task(description=prompt, expected_output="A single valid JSON object and nothing else.", agent=agent)
        result = Crew(agents=[agent], tasks=[task], verbose=False).kickoff()
        return getattr(result, "raw", None) or str(result)

    async with llm_service._semaphore():
        if on_start:
            on_start()
        try:
            text = await asyncio.wait_for(asyncio.to_thread(_kick), timeout=settings.agent_timeout_s)
        except asyncio.TimeoutError:
            raise llm_service.LLMTimeout(f"CrewAI task exceeded {settings.agent_timeout_s:.0f}s")
    return text, holder.get("llm").meta if holder.get("llm") else {"engine": "crewai"}


async def generate(role, goal, system, prompt, on_start=None, on_progress=None, on_note=None):
    """Returns (text, meta). meta['engine'] says which path produced the text."""
    engine, _ = resolve_engine()
    reason = None
    if engine == "crewai":
        try:
            text, meta = await run_crewai(role, goal, system, prompt, on_start, on_progress)
            if text and "{" in text:
                meta = dict(meta or {})
                meta["engine"] = "crewai"
                return text, meta
            reason = "CrewAI returned no JSON"
        except llm_service.LLMTimeout:
            raise
        except Exception as exc:  # noqa: BLE001 - any CrewAI/API-mismatch problem falls back
            reason = f"{type(exc).__name__}: {str(exc)[:120]}"
        if on_note:
            on_note(f"CrewAI call failed ({reason}); retrying with the direct Ollama client.")
    text, meta = await llm_service.chat([{"role": "system", "content": system}, {"role": "user", "content": prompt}], json_mode=True,
                                        on_start=on_start if engine != "crewai" else None, on_progress=on_progress)
    if reason:
        meta["fallback_reason"] = reason
    return text, meta
