"""The upload service's logic, independent of any web framework. Tested directly and through the web app."""
import os

import upload

MAX_BODY = 5_000_000
_engine = {}


def engine_status():
    """Tries to load the analysis engine once and remembers the outcome. Lets a broken install explain itself."""
    if not _engine:
        try:
            import report  # noqa: F401  (this imports pyfixest and the rest of the engine)
            _engine.update(ready=True, error=None)
        except Exception as e:
            _engine.update(ready=False, error=(type(e).__name__ + ": " + str(e))[:200])
    return _engine["ready"], _engine["error"]


def process(method, raw_body=b""):
    """Returns (status, payload dict). Never raises."""
    import json
    if method == "GET":
        ready, err = engine_status()
        return 200, {"status": "ok", "engine_ready": ready, "engine_error": err,
                     "ai_suggestions": bool(os.environ.get("ANTHROPIC_API_KEY"))}
    if method != "POST":
        return 405, {"error": "Use POST."}
    if len(raw_body) > MAX_BODY:
        return 413, {"error": "The file is too large. The limit is 4 MB."}
    try:
        body = json.loads(raw_body.decode("utf-8"))
        action = body["action"]
    except Exception:
        return 400, {"error": "The request could not be read."}
    try:
        if action == "map":
            return 200, upload.suggest_mapping(body)
        if action == "run":
            return 200, upload.analyze(body.get("csv", ""), body.get("mapping", {}), body.get("options", {}))
        return 400, {"error": "Unknown action."}
    except upload.DataError as e:
        return 200, {"ok": False, "checks": [{"level": "fail", "text": str(e)}]}
    except Exception:
        return 500, {"error": "Something went wrong on the server. Please try again."}
