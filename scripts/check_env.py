"""Pre-flight check:  python scripts/check_env.py"""
import importlib
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
ok = True


def line(flag, msg):
    global ok
    print(("[ OK ] " if flag else "[FAIL] ") + msg)
    ok = ok and flag


print(f"Python {sys.version.split()[0]}")
line(sys.version_info >= (3, 10), "Python >= 3.10")
for mod in ["fastapi", "uvicorn", "pydantic", "z3", "pymongo", "dotenv"]:
    try:
        importlib.import_module(mod)
        line(True, f"import {mod}")
    except ImportError:
        line(False, f"import {mod}  ->  pip install -r requirements-core.txt")
try:
    import z3
    x = z3.Real("x"); s = z3.Solver(); s.add(x > 1, x < 0)
    line(s.check() == z3.unsat, f"Z3 {z3.get_version_string()} solves a trivial UNSAT problem")
except Exception as e:  # noqa: BLE001
    line(False, f"Z3 sanity check: {e}")
print("[info] CrewAI:", "installed" if importlib.util.find_spec("crewai") else "not installed (direct Ollama client will be used)")
try:
    from backend.config import settings
    from backend.database import db
    db.connect()
    h = db.health()
    print(f"[{'OK' if h['status'] == 'ok' else 'WARN'}] MongoDB: {h['status']} ({h['mode']}) {h['detail']}")
    from backend.services.llm_service import model_status
    m = model_status()
    line(m["ollama_reachable"], f"Ollama reachable at {settings.ollama_url}")
    line(m["model_available"], f"Model '{settings.model_name}' present" + ("" if m["model_available"] else f"  (installed: {', '.join(m['available_models']) or 'none'})"))
    from backend.verification.rule_engine import load_rule_set
    line(True, f"Rule set loaded: {load_rule_set(force=True)['version']}")
except Exception as e:  # noqa: BLE001
    line(False, f"backend check: {e}")
print("\nAll checks passed." if ok else "\nSome checks failed. See README troubleshooting.")
sys.exit(0 if ok else 1)
