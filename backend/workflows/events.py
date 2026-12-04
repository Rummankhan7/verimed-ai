"""In-process event bus feeding the SSE endpoint. Events of the latest run per case are replayable."""
import threading

from ..database import now_iso


class EventBus:
    def __init__(self):
        self._events = {}
        self._lock = threading.Lock()

    def reset(self, case_id, channel):
        with self._lock:
            self._events[case_id] = [e for e in self._events.get(case_id, []) if e["channel"] != channel]

    def emit(self, case_id, channel, etype, **data):
        with self._lock:
            lst = self._events.setdefault(case_id, [])
            seq = max([e["seq"] for e in lst], default=0) + 1
            ev = {"seq": seq, "ts": now_iso(), "channel": channel, "type": etype, "case_id": case_id, **data}
            lst.append(ev)
        return ev

    def get(self, case_id, channel, after=0):
        with self._lock:
            return [e for e in self._events.get(case_id, []) if e["channel"] == channel and e["seq"] > after]


bus = EventBus()
