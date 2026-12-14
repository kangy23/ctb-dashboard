"""Record only the current dashboard Claude session ID, never the prompt.

Optional process-scoped hook for installations without the external bridge.
No user settings file is edited. Runs isolated with the standard library.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys
import tempfile


def parent_claude():
    pid = os.getppid()
    for _ in range(8):
        if pid <= 1:
            return
        base = Path("/proc") / str(pid)
        name = (base / "comm").read_text().strip()
        if re.fullmatch(r"(?:claude(?:\.exe)?|\d+\.\d+\.\d+)", name):
            return pid
        stat = (base / "stat").read_text().rsplit(")", 1)[1].split()
        pid = int(stat[1])


def record(root: Path, pane: str, pid: int, data):
    if not isinstance(data, dict) or not re.fullmatch(r"%[0-9]{1,12}", pane) or not pid:
        return
    event = data.get("hook_event_name")
    session = data.get("session_id")
    if event not in ("SessionStart", "Stop", "UserPromptSubmit"):
        return
    if not isinstance(session, str) or not re.fullmatch("[a-fA-F0-9-]{20,64}", session):
        return
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink():
        return
    with tempfile.NamedTemporaryFile(mode="w", dir=root, delete=False) as tmp:
        json.dump({"event":event, "session_id":session}, tmp)
    os.replace(tmp.name, root / f"{pane[1:]}.{pid}.json")


if __name__ == "__main__":
    # A failure in this optional index must never hold up the interactive CLI.
    try:
        record(Path(sys.argv[1]), os.environ.get("TMUX_PANE",""),
               parent_claude(), json.loads(sys.stdin.buffer.read(2_000_000)))
    except (ValueError, OSError, IndexError, TypeError, RecursionError):
        pass
