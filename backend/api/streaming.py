"""Server-Sent Events stream for live agent updates."""
import asyncio
import json

from fastapi import Request
from fastapi.responses import StreamingResponse

from ..workflows.events import bus


def sse_response(request: Request, case_id: str, channel: str, after: int = 0):
    async def gen():
        seq, idle, done = after, 0.0, False
        yield "retry: 2000\n\n"
        while not done:
            for e in bus.get(case_id, channel, seq):
                seq = e["seq"]
                yield f"id: {seq}\ndata: {json.dumps(e, default=str)}\n\n"
                if e["type"] == "workflow" and e.get("status") in ("completed", "failed"):
                    done = True
            if done or await request.is_disconnected():
                break
            await asyncio.sleep(0.25)
            idle += 0.25
            if idle >= 15:
                idle = 0
                yield ": keep-alive\n\n"
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"})
