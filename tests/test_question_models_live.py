import pytest
from live_board import open_board, _session
from test_reading_live import mock


@pytest.mark.parametrize("width",[1360,390,320])
def test_top_model_menu_preserves_input_and_scopes_session(width):
    name="codex_alpha"
    with open_board(touch=width<500) as p:
        p.set_viewport_size(dict(width=width,height=570 if width==320 else 844))
        p.ctb_sessions.append(_session(name))
        mock(p,name=name)
        sent=[]
        def handle(route):
            assert route.request.headers.get("x-ctb-secret")=="test-token"
            if route.request.method=="GET":
                return route.fulfill(json={"provider":"codex","current":"gpt-test-1","effort":"high",
                    "models":[dict(id=f"gpt-test-{n}",label=f"GPT-6.{n}-Astra",efforts=["low","high","persistent"])
                              for n in range(1,10)]})
            sent.append(route.request.post_data_json)
            if len(sent)==1:return route.fulfill(status=409,json={"detail":"초안이 있습니다"})
            route.fulfill(json={"submitted":True,"applied":True,"effort":"high"})
        p.route("**/api/sessions/*/models",handle)
        p.locator(".con-input").fill("나중에 보낼 입력")
        top=p.locator("[data-model-btn]")
        if not top.is_visible():p.locator(".con-head-more").click()
        top.click()
        item=p.locator('[data-model-id=gpt-test-9]')
        item.wait_for()
        assert p.locator("[data-model-menu] [aria-current=true]").inner_text().startswith("GPT-6.1")
        assert p.locator(".cm-effort").first.input_value()=="high"
        assert p.locator(".cm-popup").evaluate("e=>e.scrollWidth<=e.clientWidth+1 && e.getBoundingClientRect().right<=innerWidth && e.getBoundingClientRect().bottom<=innerHeight")
        p.locator(".cm-effort").last.select_option("high")
        item.click()
        p.wait_for_selector(".cm-error")
        assert "초안" in p.locator(".cm-error").inner_text()
        item.click()
        p.wait_for_selector(".cm-popup",state="detached")
        assert sent==[{"model":"gpt-test-9","effort":"high"}]*2
        assert p.locator(".con-input").input_value()=="나중에 보낼 입력"
        if not top.is_visible():p.locator(".con-head-more").click()
        top.click()
        item.wait_for()
        p.keyboard.press("Escape")
        assert not p.locator(".cm-popup").count() and p.locator(".con-input").is_visible()
        assert not p.ctb_keys and not p.ctb_posted


def test_followup_model_history_consent_and_draft():
    with open_board() as p:
        mock(p)
        p.locator(".cr-ask").click()
        p.locator('[data-cr-provider="claude"]').click()
        p.locator('[data-cr-model="claude"]').select_option('sonnet')
        q=p.locator(".cr-form textarea")
        q.fill("첫 질문")
        q.press("Enter")
        p.wait_for_selector(".cr-reply")
        assert p.packets[-1]["model"]=="sonnet"
        q.fill("두 번째 질문")
        p.locator('[data-cr-provider=codex]').click()
        assert q.input_value()=="두 번째 질문"
        share=p.locator(".cr-share input")
        assert not share.is_checked()
        q.press("Enter")
        p.wait_for_function("document.querySelectorAll('.cr-reply').length===2")
        assert p.packets[-1]["model"]=="codex" and not p.packets[-1]["history"]
        assert p.locator('.cr-by').all_text_contents()[:2]==['Claude · Sonnet','Codex · 기본 모델']
        p.locator('[data-cr-provider=claude]').click()
        assert not share.is_checked()
        share.check()
        q.fill("이전 문답도")
        q.press("Enter")
        p.wait_for_function("document.querySelectorAll('.cr-reply').length===3")
        assert p.packets[-1]["model"]=="sonnet" and len(p.packets[-1]["history"])==2
        assert not p.ctb_keys and not p.ctb_posted


def test_question_defaults_to_auto_and_explains_model_choice():
    with open_board() as p:
        mock(p)
        sent=[]
        def ask(route):
            sent.append(route.request.post_data_json)
            route.fulfill(json=dict(answer="변화율 25%",provider="codex",label="Codex · GPT-6.3-Astra",
                                 effort="max",reason="확인한 잔여량 45%",as_of=1797210000000))
        p.route("**/api/sessions/*/result-question",ask)
        p.locator(".cr-ask").click()
        assert p.locator("[data-cr-provider=auto]").get_attribute("aria-pressed")=="true"
        assert "최고 품질" in p.locator(".cr-auto").inner_text()
        q=p.locator(".cr-form textarea")
        q.fill("변화율")
        q.press("Enter")
        p.wait_for_selector(".cr-reply")
        assert sent[0]["model"]=="auto" and not sent[0]["history"]
        caption=p.locator(".cr-by").inner_text()
        assert all(x in caption for x in ("자동","GPT-6.3-Astra","max","45%"))
        assert not p.locator(".cr-share input").is_checked()
        p.locator("[data-cr-provider=claude]").click()
        p.locator("[data-cr-model=claude]").select_option("opus")
        p.reload(wait_until="domcontentloaded")
        mock(p)
        p.locator(".cr-ask").click()
        assert p.locator("[data-cr-provider=claude]").get_attribute("aria-pressed")=="true"
        assert p.locator("[data-cr-model=claude]").input_value()=="opus"
