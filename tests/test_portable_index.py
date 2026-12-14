import json
from pathlib import Path
import shlex
import stat

from ctb_dashboard import portable_hook, usage


def test_id_only_in_own_directory(tmp_path):
    data = dict(hook_event_name="UserPromptSubmit",session_id="01234567-abcd-0123-abcd-123456789abc",
                prompt="sensitive test prompt", cwd="/do-not-store")
    portable_hook.record(tmp_path, "%8", 1234, data)
    target = tmp_path / "8.1234.json"
    assert json.loads(target.read_bytes()) == {"session_id":data["session_id"],"event":"UserPromptSubmit"}
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    for bad in ("..", "%8/other", "8", "", "%9000.1"):
        portable_hook.record(tmp_path, bad, 8888, data)
    portable_hook.record(tmp_path,"%6",5555,{**data,"session_id":"../bad"})
    assert list(tmp_path.iterdir()) == [target]


def test_optional_process_settings_preserve_existing_status_line(monkeypatch,tmp_path):
    monkeypatch.setenv("CTB_CLAUDE_USAGE","1")
    monkeypatch.setenv("CTB_PORTABLE_INDEX","1")
    monkeypatch.setenv("CTB_CLAUDE_HOOK_DIR",str(tmp_path/"test path"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR",str(tmp_path))
    settings = tmp_path/"settings.json"
    settings.write_text('{"statusLine":{"command":"custom"}}')
    flag, raw = shlex.split(usage.statusline_settings())
    assert flag == "--settings"
    data = json.loads(raw)
    assert "statusLine" not in data and sorted(data["hooks"]) == ["SessionStart","Stop","UserPromptSubmit"]
    command = data["hooks"]["Stop"][0]["hooks"][0]["command"]
    assert Path(portable_hook.__file__).name in command and "test path" in command
    assert json.loads(settings.read_bytes())["statusLine"]["command"] == "custom"
    settings.unlink()
    data=json.loads(shlex.split(usage.statusline_settings())[1])
    assert "statusLine" in data and "hooks" in data
