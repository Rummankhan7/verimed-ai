"""Local Ollama client (stdlib only). Never falls back to a cloud model.

Blocking HTTP streaming runs in a worker thread; a per-event-loop semaphore limits how many
requests hit the single shared local model at once (default 1, see OLLAMA_MAX_CONCURRENT)."""
import asyncio
import json
import socket
import time
import urllib.error
import urllib.request

from ..config import settings


class LLMError(Exception):
    kind = "error"


class LLMUnavailable(LLMError):
    kind = "unavailable"


class LLMTimeout(LLMError):
    kind = "timeout"


class LLMMalformed(LLMError):
    kind = "malformed"


_sems = {}


def _semaphore():
    key = id(asyncio.get_running_loop())
    if key not in _sems:
        _sems[key] = asyncio.Semaphore(max(1, settings.ollama_max_concurrent))
    return _sems[key]


def _stream_chat(messages, json_mode, max_tokens, on_token):
    body = {"model": settings.model_name, "messages": messages, "stream": True,
            "keep_alive": settings.keep_alive,
            "options": {"num_ctx": settings.num_ctx, "num_predict": max_tokens or settings.max_tokens,
                        "temperature": settings.temperature}}
    if json_mode:
        body["format"] = "json"
    req = urllib.request.Request(settings.ollama_url + "/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    deadline = time.monotonic() + settings.agent_timeout_s
    parts, count, done_reason = [], 0, None
    try:
        with urllib.request.urlopen(req, timeout=settings.llm_connect_timeout_s + 60) as resp:
            for raw in resp:
                if time.monotonic() > deadline:
                    raise LLMTimeout(f"Model did not finish within {settings.agent_timeout_s:.0f}s")
                raw = raw.strip()
                if not raw:
                    continue
                chunk = json.loads(raw)
                if chunk.get("error"):
                    raise LLMError(str(chunk["error"])[:300])
                piece = (chunk.get("message") or {}).get("content", "")
                if piece:
                    parts.append(piece)
                    count += 1
                    if on_token and count % 12 == 0:
                        on_token(count, "".join(parts))
                if chunk.get("done"):
                    done_reason = chunk.get("done_reason")
                    break
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode()[:200]
        except Exception:  # noqa: BLE001
            pass
        raise LLMUnavailable(f"Ollama returned HTTP {exc.code}: {detail} (is model '{settings.model_name}' pulled?)")
    except urllib.error.URLError as exc:
        raise LLMUnavailable(f"Cannot reach Ollama at {settings.ollama_url}: {exc.reason}")
    except (socket.timeout, TimeoutError):
        raise LLMTimeout("Timed out waiting for the model")
    except ConnectionError as exc:
        raise LLMUnavailable(f"Connection to Ollama failed: {exc}")
    return "".join(parts), count, done_reason


async def chat(messages, json_mode=True, max_tokens=None, on_start=None, on_progress=None):
    """Returns (text, meta). Raises LLMUnavailable / LLMTimeout / LLMError."""
    loop = asyncio.get_running_loop()
    async with _semaphore():
        if on_start:
            on_start()
        t0 = time.monotonic()

        def cb(n, partial):
            if on_progress:
                loop.call_soon_threadsafe(on_progress, n, partial)

        text, count, reason = await asyncio.to_thread(_stream_chat, messages, json_mode, max_tokens, cb)
    if not text.strip():
        raise LLMMalformed("The model returned an empty answer (it may have used its whole token budget before answering; raise MAX_TOKENS).")
    return text, {"chunks": count, "seconds": round(time.monotonic() - t0, 1), "model": settings.model_name,
                  "truncated": reason == "length", "engine": "direct"}


def extract_json(text):
    """Parse model output into a dict; tolerates code fences, prose around JSON, and truncation."""
    s = (text or "").strip()
    if s.startswith("```"):
        s = s.strip("`")
        if s.lower().startswith("json"):
            s = s[4:]
    i = s.find("{")
    if i < 0:
        raise LLMMalformed("Model output contained no JSON object")
    s = s[i:]
    try:
        obj, _ = json.JSONDecoder().raw_decode(s)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    # repair truncated JSON: close open strings / brackets
    stack, in_str, esc = [], False, False
    for ch in s:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]" and stack:
            stack.pop()
    fixed = s + ('"' if in_str else "")
    fixed = fixed.rstrip().rstrip(",")
    fixed += "".join(reversed(stack))
    try:
        obj = json.loads(fixed)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError as exc:
        raise LLMMalformed(f"Model output was not valid JSON ({exc.msg})")
    raise LLMMalformed("Model output was not a JSON object")


def model_status():
    """Synchronous health probe used by the dashboard."""
    out = {"ollama_url": settings.ollama_url, "model": settings.model_name, "ollama_reachable": False,
           "model_available": False, "digest": None, "available_models": [], "error": None}
    try:
        with urllib.request.urlopen(settings.ollama_url + "/api/tags", timeout=3) as resp:
            tags = json.loads(resp.read().decode())
        out["ollama_reachable"] = True
        models = tags.get("models", [])
        out["available_models"] = [m.get("name") for m in models]
        for m in models:
            if m.get("name") == settings.model_name or m.get("name", "").split(":")[0] == settings.model_name:
                out["model_available"], out["digest"] = True, m.get("digest")
                break
        if not out["model_available"]:
            out["error"] = f"Model '{settings.model_name}' not found in Ollama. Run `ollama list` and set MODEL_NAME."
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"Ollama not reachable at {settings.ollama_url}: {str(exc)[:120]}"
    return out
