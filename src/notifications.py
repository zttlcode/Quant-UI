"""Only delivery preferences, never model settings or mail recipients."""
import json
import os
import tempfile
from pathlib import Path

from starlette.responses import JSONResponse

STRATEGIES = ("fuzzy_ma", "tea_radical_nature")
KINDS = ("etf", "stock")
SETTINGS = Path.home() / ".local/state/quant-daily/notifications.json"


def read_preferences():
    if not SETTINGS.exists():
        return {s: {kind: True for kind in KINDS} for s in STRATEGIES}
    obj = json.loads(SETTINGS.read_text(encoding="utf-8"))
    if (not isinstance(obj, dict) or set(obj) != set(STRATEGIES)
            or any(not isinstance(row, dict) or set(row) != set(KINDS)
                   or any(type(value) is not bool for value in row.values())
                   for row in obj.values())):
        raise ValueError("Invalid notification preferences")
    return obj


def save_preference(strategy, kind, enabled):
    import fcntl
    SETTINGS.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with SETTINGS.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        current = read_preferences()
        current[strategy][kind] = enabled
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                             dir=SETTINGS.parent, delete=False) as f:
                tmp = Path(f.name)
                json.dump(current, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, SETTINGS)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        return current


async def notifications(request):
    headers = {"Cache-Control": "no-store"}
    def error(status, reason):
        return JSONResponse({"error": reason}, status_code=status, headers=headers)
    try:
        if request.method == "GET":
            prefs = read_preferences()
        else:
            from .config.settings import get_config
            origin = get_config().notification_origin
            if (not origin or request.headers.get("origin") != origin
                    or request.headers.get("x-quant-ui") != "preferences"):
                return error(403, "Use the local Quant-UI site")
            if request.headers.get("content-type","").split(";")[0] != "application/json":
                return error(415, "Expected JSON")
            body = await request.body()
            if len(body) > 1024:
                return error(413, "Invalid size")
            try:
                patch = json.loads(body)
            except (ValueError, UnicodeError):
                return error(400, "Invalid JSON")
            if (not isinstance(patch, dict) or set(patch) != {"strategy", "kind", "enabled"}
                    or patch["strategy"] not in STRATEGIES or patch["kind"] not in KINDS
                    or type(patch["enabled"]) is not bool):
                return error(400, "Invalid preference")
            prefs = save_preference(**patch)
        return JSONResponse(prefs, headers=headers)
    except (OSError, ValueError):
        return error(503, "Notification settings unavailable")
