"""Start only a local standalone instance, without displacing another server."""
import os
from pathlib import Path
import shutil
import stat

from dotenv import dotenv_values
import uvicorn

ROOT = Path(__file__).resolve().parents[1]


def main():
    cfg = ROOT / ".env"
    if cfg.is_symlink() or stat.S_IMODE(cfg.stat().st_mode) & 0o077:
        raise SystemExit("개인 제어 키 파일의 접근 권한을 확인하세요. chmod 600 .env")
    config = dotenv_values(cfg, interpolate=False)
    key = config.get("CTB_CONTROL_SECRET")
    if not key or len(key) < 24:
        raise SystemExit("제어 키가 비어 있거나 너무 짧습니다. .env를 확인하세요.")
    if not shutil.which("tmux"):
        raise SystemExit("tmux를 찾을 수 없습니다.")
    if not any(shutil.which(cmd) for cmd in ("claude","codex")):
        print("Claude 또는 Codex CLI를 설치하고 로그인하면 새 AI 탭을 열 수 있습니다.", flush=True)
    env = os.environ
    env["CTB_CONTROL_SECRET"] = key
    env["CTB_BIND_HOST"] = "127.0.0.1"
    env["CTB_DASHBOARD_SOURCE"] = str(ROOT)
    env["CTB_PORTABLE_INDEX"] = "1"
    for key, default in (
        ("CTB_BIND_PORT","8420"), ("CTB_PROJECTS_ROOT","~/projects"),
        ("CTB_STATE_DIR","~/.local/state/ctb-dashboard"), ("CTB_CLAUDE_USAGE","1"),
        ("CTB_HELP_LOGIN_SHELL","1"), ("CTB_NEW_CONTINUE","0"),
    ):
        env.setdefault(key, os.path.expanduser(config.get(key) or default))
    state = Path(env["CTB_STATE_DIR"]).expanduser()
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    env["CTB_CLAUDE_HOOK_DIR"] = str(state / "claude-session-index")
    env["CTB_HISTORY_DIR"] = str(state / "history")
    env["CTB_HISTORY_TOOL"] = str(ROOT / "tools/ctbproj")
    if not (0 < int(env["CTB_BIND_PORT"]) <= 65535):
        raise SystemExit("CTB_BIND_PORT 범위를 확인하세요.")
    from ctb_dashboard import server
    host, port = server.BIND_HOST, server.BIND_PORT
    if not server._port_is_free(host, port):
        raise SystemExit(f"{port} 포트를 사용 중입니다. CTB_BIND_PORT를 다른 값으로 지정하세요.")
    print(f"대시보드 http://{host}:{port}/?board=1", flush=True)
    uvicorn.run(server.app, host=host, port=port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
