import pytest
from live_board import open_board, _session
from test_reading_live import mock, ALPHA

@pytest.mark.parametrize("width",[1440,390,320])
def test_usage_in_reader_and_terminal_not_in_copied_reply(width):
    with open_board() as p:
        p.set_viewport_size(dict(width=width,height=670))
        usage=dict(provider="Claude",total=21345,input=21000,output=345,cache_read=19300,reasoning=0,
                   limits=[dict(minutes=300,remaining=87.5,reset=1797670776),dict(minutes=10080,remaining=60)],as_of=1797210000000)
        turns=[ALPHA[0],dict(ALPHA[1],usage=usage)]
        mock(p,turns)
        end=p.locator("[data-ctb-usage]").last
        end.wait_for(state="attached")
        assert "21,345 토큰" in end.get_attribute("data-ctb-usage")
        assert "계정 잔여" not in end.text_content()
        p.locator(".cr-toggle").click()
        p.wait_for_selector(".cr-usage summary")
        assert "주간 60%" in p.locator(".cr-usage").inner_text()
        p.locator(".cr-usage summary").click()
        assert "갱신 시각" in p.locator(".cr-usage").inner_text()
        assert "캐시 읽기 19,300" in p.locator(".cr-usage").inner_text()
        assert p.locator(".cr-page").evaluate("e=>e.scrollWidth<=e.clientWidth+2")
        p.locator(".cr-prev").click()
        assert not p.locator(".cr-usage").count()


def test_selected_agent_stays_on_return_refresh_and_until_explicit_reverse():
    with open_board() as p:
        p.set_default_timeout(6500)
        p.ctb_sessions.extend([_session("codex_alpha"),_session("codex_beta")])
        p.route("**/api/sessions/*/results**",lambda r:r.fulfill(json={"items":[],"turns":[],"revision":"1"}))
        def switch(r):
            src=r.request.url.split('/')[-2]
            assert src in ("codex_alpha","claude_alpha")
            dst="codex" if src.startswith("claude_") else "claude"
            r.fulfill(json=dict(session=dst+"_alpha",created=False,to=dst,handoff_text="시작 전 안내"))
        p.route("**/api/sessions/*/switch-agent",switch)
        def jump(name):
            p.evaluate("name=>window.ctbConsole.open(name)",name)
        def now(name):
            p.wait_for_function("name=>window.ctbConsole._state.session===name",arg=name)
        p.reload(wait_until="domcontentloaded")
        p.wait_for_selector("[data-session-name=codex_alpha]")
        jump("claude_alpha")
        p.locator(".con-input").fill("Claude 초안")
        p.locator("[data-swap-agent]").click()
        now("codex_alpha")
        p.locator(".con-input").fill("Codex 초안")
        jump("claude_beta")
        now("claude_beta")
        assert p.locator("[data-switch-session=codex_beta]").count()==1
        assert p.locator("[data-switch-session=claude_beta]").count()==1
        assert not p.locator("[data-switch-session=claude_alpha]").count()
        p.locator("[data-switch-session=codex_alpha]").click()
        now("codex_alpha")
        assert p.locator(".con-input").input_value()=="Codex 초안"
        p.reload(wait_until="domcontentloaded")
        p.wait_for_selector("[data-session-name=codex_alpha]")
        jump("claude_alpha")
        now("codex_alpha")
        p.locator("[data-swap-agent]").click()
        now("claude_alpha")
        assert p.locator(".con-input").input_value()=="Claude 초안"
        jump("codex_alpha")
        now("claude_alpha")
        assert not p.ctb_keys and not p.ctb_posted
