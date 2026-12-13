"""System tools (issue #3): system.info + app.launch (allowlisted)."""
from __future__ import annotations

import os
import platform
import shutil
import socket
import subprocess

from companion.tools import ToolDef, register


def system_info(settings, **_kw) -> dict:
    usage = shutil.disk_usage(os.path.dirname(__file__))
    return {
        "ok": True,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "hostname": socket.gethostname(),
        "cpu_count": os.cpu_count(),
        "disk_free_gb": round(usage.free / 1e9, 1),
        "disk_total_gb": round(usage.total / 1e9, 1),
    }


def _app_allowlist(settings) -> list[str]:
    return [a.strip().lower() for a in str(settings.tool_app_allowlist).split(",") if a.strip()]


def app_launch(settings, name: str = "", args=None, **_kw) -> dict:
    allow = _app_allowlist(settings)
    base = os.path.basename(str(name)).lower()
    if base in ("", "."):
        return {"ok": False, "error": "app name required"}
    if base not in allow:
        return {"ok": False, "error": f"{base!r} is not in TOOL_APP_ALLOWLIST"}
    argv = [str(name)] + [str(a) for a in (args or [])]
    kwargs = {}
    if os.name == "nt":  # detach from this console (DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP)
        kwargs["creationflags"] = 0x00000008 | 0x00000200
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(argv, shell=False, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kwargs)
    return {"ok": True, "pid": proc.pid, "name": base}


register(ToolDef(
    name="system.info",
    description="Report host platform, Python version, CPU count, and free disk space.",
    parameters={"type": "object", "properties": {}},
    handler=system_info,
    risk="low",
    summarize=lambda args: "check the system status",
))

register(ToolDef(
    name="app.launch",
    description="Launch a program from the TOOL_APP_ALLOWLIST (by executable name, with optional argument list).",
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Executable name, e.g. 'notepad'."},
            "args": {"type": "array", "items": {"type": "string"}, "description": "Optional argument list."},
        },
        "required": ["name"],
    },
    handler=app_launch,
    risk="medium",
    enabled=lambda settings: bool(_app_allowlist(settings)),
    summarize=lambda args: f"open {args.get('name', '?')}",
))
