"""A support question never goes into the work pane. Only -X cancel may touch it."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from ctb_dashboard import server, tech_help as tech

AUTH = {"X-CTB-Secret": "test-secret"}
NAME = "claude_모의창"
PATH = "/api/sessions/" + NAME
COPY = tech.InputStatus("%31", "copy_mode")
READY = tech.InputStatus("%31", "ready")


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(server, "_CONTROL_SECRET", AUTH["X-CTB-Secret"])
    monkeypatch.setattr(server, "session_exists", lambda name: name == NAME)
    monkeypatch.setattr(server, "_cached_state", {"sessions": [
        {"name": NAME, "state": "waiting", "last_prompt": "PRIVATE", "work_context": "SECRET"},
    ]})
    return TestClient(server.app)


@pytest.mark.parametrize("method,path,body", [
    ("get", PATH + "/input-status", None),
    ("post", PATH + "/resume-input", {"pane": "%31"}),
    ("post", "/api/tech-help", {"question": "도움"}),
])
def test_requires_control_token(client, method, path, body):
    assert client.request(method, path, json=body).status_code == 403


@pytest.mark.parametrize("suffix,reason", [
    ("|0|0|0|", "ready"), ("copy-mode|1|0|0|1", "copy_mode"),
    ("view-mode|1|0|0|", "other_mode"), ("|0|1|0|", "input_off"),
    ("|0|0|1|", "dead"),
])
def test_exact_pane_and_mode(monkeypatch, suffix, reason):
    def query(name, fmt):
        assert name == "=" + NAME + ":"
        assert "pane_mode" in fmt and "pane_title" not in fmt and "pane_current_path" not in fmt
        return NAME + "|%31|" + suffix
    monkeypatch.setattr(tech, "_pane_query", query)
    result = tech.inspect_input(NAME)
    assert result.reason == reason and result.pane == "%31"
    assert result.selection == suffix.endswith("|1")


@pytest.mark.parametrize("output", [None, "||||||", NAME + "2|%31||0|0|0|",
                                     NAME + "|other|copy-mode|1|0|0|0"])
def test_unknown_or_wrong_target_is_never_ready(monkeypatch, output):
    monkeypatch.setattr(tech, "_pane_query", lambda *_: output)
    assert tech.inspect_input(NAME).reason == "unavailable"


@pytest.mark.parametrize("action,body", [
    ("prompt", {"text": "더 붙이지 마세요"}), ("prompt", {"text": "개인", "shell": True}),
    ("key", {"key": "Enter"}), ("interrupt", {}),
])
def test_block_before_paste_or_keys(client, monkeypatch, action, body):
    monkeypatch.setattr(server, "_inspect_input", lambda name: COPY)
    for fn in ("send_prompt", "send_key", "send_interrupt", "send_shell_line"):
        monkeypatch.setattr(server, fn, lambda *_: pytest.fail("work pane must remain untouched"))
    res = client.post(f"{PATH}/{action}", headers=AUTH, json=body)
    assert res.status_code == 409 and res.json()["reason"] == "copy_mode"
    assert "복사 모드" in res.json()["message"]


def test_status_and_release_by_verified_id(client, monkeypatch):
    monkeypatch.setattr(server, "_inspect_input", lambda name: COPY)
    data = client.get(PATH + "/input-status", headers=AUTH).json()
    assert data["pane"] == "%31" and data["state"] == "waiting"
    assert "PRIVATE" not in str(data)
    checks = iter([COPY, READY])
    monkeypatch.setattr(tech, "inspect_input", lambda name: next(checks))
    calls = []
    def run(argv, **kwargs):
        calls.append(argv)
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(tech.subprocess, "run", run)
    res = client.post(PATH + "/resume-input", headers=AUTH, json={"pane": data["pane"]})
    assert res.status_code == 200 and res.json()["reason"] == "ready"
    assert calls == [["tmux", "send-keys", "-t", "%31", "-X", "cancel"]]


@pytest.mark.parametrize("seen", [READY, tech.InputStatus("%93", "copy_mode"),
                                  tech.InputStatus("%31", "input_off")])
def test_never_reset_a_replaced_or_normal_pane(client, monkeypatch, seen):
    monkeypatch.setattr(tech, "inspect_input", lambda name: seen)
    res = client.post(PATH + "/resume-input", headers=AUTH, json={"pane": "%31"})
    assert res.status_code == 409


def test_recheck_after_repair(client, monkeypatch):
    monkeypatch.setattr(tech, "inspect_input", lambda name: COPY)
    monkeypatch.setattr(tech.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0))
    res = client.post(PATH + "/resume-input", headers=AUTH, json={"pane": "%31"})
    assert res.status_code == 409


def test_advice_context_is_bounded_and_does_not_include_work(client, monkeypatch):
    seen = []
    def answer(q, history, info):
        seen.append((q, history, info))
        return "답변입니다"
    monkeypatch.setattr(tech, "answer", answer)
    monkeypatch.setattr(server, "_inspect_input", lambda name: COPY)
    previous = [{"question": "이전 질문", "answer": "이전 답"}]
    data = {"session": NAME, "question": "  안 돼요  ", "history": previous}
    res = client.post("/api/tech-help", headers=AUTH, json=data)
    assert res.json() == {"answer": "답변입니다"}
    assert seen == [("안 돼요", previous, {"agent": "claude", "input": "copy_mode", "state": "waiting"})]
    assert client.post("/api/tech-help", headers=AUTH, json={"question": "연결"}).status_code == 200
    assert seen[-1] == ("연결", [], {})
    from ctb_dashboard import control_audit
    audit = Path(control_audit.AUDIT_PATH).read_text()
    assert "안 돼요" not in audit and "이전 질문" not in audit
    assert "tech_help" in audit


@pytest.mark.parametrize("data", [
    {"question": "  "}, {"question": "x" * 3001},
    {"question": "?", "history": [{"question": "?", "answer": "!"}] * 7},
    {"question": "?", "session": "claude_alpha:1"}, {"question": "?", "session": "/etc"},
])
def test_invalid_help_requests(client, data, monkeypatch):
    monkeypatch.setattr(tech, "answer", lambda *_: pytest.fail("must not launch"))
    assert client.post("/api/tech-help", headers=AUTH, json=data).status_code == 422


def test_help_is_tool_free_and_ephemeral(monkeypatch):
    def run(cmd, **kw):
        assert cmd[cmd.index("--tools") + 1] == ""
        assert "--no-session-persistence" in cmd and "--strict-mcp-config" in cmd
        assert "--disable-slash-commands" in cmd
        assert "CTB_CONTROL_SECRET" not in kw["env"]
        assert kw["timeout"] and "my question" not in str(cmd)
        assert json.loads(kw["input"])["question"] == "my question"
        assert not any(Path(kw["cwd"]).iterdir())
        return SimpleNamespace(returncode=0, stdout="안녕하세요\n")
    monkeypatch.setenv("CTB_CONTROL_SECRET", "test-only")
    monkeypatch.setattr(tech.subprocess, "run", run)
    assert tech.answer("my question", [], {}) == "안녕하세요"


@pytest.mark.parametrize("failure", ["exit", "missing", "timeout"])
def test_chat_failures_do_not_expose_stderr(client, monkeypatch, failure):
    def fail(*a, **kw):
        if failure == "missing":
            raise OSError("PRIVATE")
        if failure == "timeout":
            raise subprocess.TimeoutExpired("PRIVATE", 2)
        return SimpleNamespace(returncode=1, stdout="", stderr="PRIVATE")
    monkeypatch.setattr(tech.subprocess, "run", fail)
    response = client.post("/api/tech-help", json={"question": "테스트"}, headers=AUTH)
    assert response.status_code == 502 and "PRIVATE" not in response.text


def test_login_shell_is_opt_in_and_uses_argv_and_stdin_only(monkeypatch):
    calls = []
    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return SimpleNamespace(returncode=0, stdout="확인했습니다.", stderr="")
    monkeypatch.setattr(tech.subprocess, "run", run)
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.delenv("CTB_HELP_LOGIN_SHELL", raising=False)
    monkeypatch.setenv("CTB_CLAUDE_BIN", "/path including spaces/claude")
    monkeypatch.setenv("CTB_CONTROL_SECRET", "private-control-token")
    tech.answer("테스트", [], {})
    assert calls[0][0][0] == "/path including spaces/claude"
    monkeypatch.setenv("CTB_HELP_LOGIN_SHELL", "1")
    user_text = '질문 "$HOME" $(echo hello) && echo test'
    tech.explain(user_text, [], "기존 요청", "현재 결과")
    argv, kw = calls[-1]
    assert argv[:6] == ["/bin/bash", "--login", "-c", 'exec "$@"', "ctb-help", "/path including spaces/claude"]
    assert user_text not in str(argv) and json.loads(kw["input"])["question"] == user_text
    assert all(not name.startswith("CTB_") for name in kw["env"])
    assert "--no-session-persistence" in argv and argv[argv.index("--tools")+1] == ""
    assert not kw.get("shell")


@pytest.mark.parametrize("path", ["/api/tech-help", PATH+"/result-question"])
@pytest.mark.parametrize("message,reason,hint", [
    ("Not logged in · Please run /login", "login_required", "인증"),
    ("API Error: 401 authentication_error", "login_required", "인증"),
    ("API Error: 429 rate limit", "provider_limit", "한도"),
    ("unknown provider error", "upstream", "응답"),
])
def test_support_errors_are_specific_without_disclosing_provider_text(client, monkeypatch, path, message, reason, hint):
    from ctb_dashboard import control_audit
    monkeypatch.setattr(tech.subprocess, "run", lambda *args, **kwargs:
                        SimpleNamespace(returncode=1, stdout=message+" ACCOUNT_DETAIL", stderr="PRIVATE_LOG"))
    body = {"question":"private question"}
    if path.endswith("/result-question"):
        body.update(selected_request="private request", selected_answer="private response")
    res = client.post(path, headers=AUTH, json=body)
    assert res.status_code == 502 and hint in res.json()["detail"]
    log = Path(control_audit.AUDIT_PATH).read_text()
    assert json.loads(log.splitlines()[-1])["reason"] == reason
    for private in (message, "private question", "private request", "private response", "PRIVATE_LOG", "ACCOUNT_DETAIL"):
        assert private not in res.text and private not in log
