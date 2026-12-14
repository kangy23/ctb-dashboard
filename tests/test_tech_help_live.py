"""Exercise the shipped dashboard and its real keyboard handlers in Chromium."""

from urllib.parse import unquote, urlparse

import pytest

from live_board import open_board


def mock_help(page):
    page.set_default_timeout(5400)
    page.help_questions = []
    page.help_repairs = []
    page.help_modes = {"claude_alpha": "copy_mode"}
    page.help_fail = False
    page.help_held = []

    def status(route):
        assert route.request.headers["x-ctb-secret"] == "test-token"
        name = unquote(urlparse(route.request.url).path.split("/")[3])
        mode = page.help_modes.get(name, "ready")
        route.fulfill(json={"reason": mode, "state": "idle", "pane": "%43",
                            "message": "복사 모드 감지" if mode == "copy_mode" else "입력 가능"})

    def repair(route):
        assert route.request.headers["x-ctb-secret"] == "test-token"
        name = unquote(urlparse(route.request.url).path.split("/")[3])
        page.help_repairs.append((name, route.request.post_data_json))
        page.help_modes[name] = "ready"
        status(route)

    def chat(route):
        assert route.request.headers["x-ctb-secret"] == "test-token"
        page.help_questions.append(route.request.post_data_json)
        if page.help_fail:
            return route.fulfill(status=502, json={"detail": "다시 시도해 주세요."})
        if route.request.post_data_json["question"] == "기다림":
            page.help_held.append(route)
            return
        route.fulfill(json={"answer": "확인했어요. <img src=x onerror=bad()>"})

    page.route("**/api/sessions/*/input-status", status)
    page.route("**/api/sessions/*/resume-input", repair)
    page.route("**/api/tech-help", chat)


def console(page, name="claude_alpha"):
    page.evaluate("name => window.ctbConsole.open(name)", name)
    page.wait_for_selector("#ctb-console")


def help_window(page):
    if not page.locator("[data-tech-help]").is_visible():
        page.locator(".con-head-more").click()
    page.locator("[data-tech-help]").click()
    page.wait_for_selector("#ctb-tech-help[open]")


def test_console_isolation_history_ime_and_sanitized_plain_text():
    with open_board() as p:
        mock_help(p)
        console(p)
        p.locator(".con-input").fill("작업창 개인 초안")
        help_window(p)
        p.wait_for_selector("#tech-repair")
        assert not p.help_questions and not p.help_repairs
        q = p.locator("#tech-question")
        q.fill("한글")
        q.dispatch_event("keydown", {"key": "Enter", "isComposing": True})
        assert not p.help_questions
        q.press("Shift+Enter")
        p.keyboard.type("1yn?")
        assert not p.ctb_keys
        assert p.locator("#tech-session").input_value() == "claude_alpha"
        q.press("Enter")
        p.wait_for_selector(".tech-answer")
        assert p.help_questions == [{"session": "claude_alpha", "question": "한글\n1yn?", "history": []}]
        assert p.locator(".tech-answer img").count() == 0
        assert "img" in p.locator(".tech-answer").inner_text()
        q.fill("더 알려줘")
        q.press("Escape")
        p.wait_for_selector("#ctb-tech-help", state="hidden")
        assert p.locator("#ctb-console").is_visible()
        assert p.locator(".con-input").input_value() == "작업창 개인 초안"
        help_window(p)
        assert q.input_value() == "더 알려줘"
        p.locator("#tech-send").click()
        p.wait_for_function("document.querySelectorAll('.tech-answer').length === 2")
        assert p.help_questions[-1]["history"] == [
            {"question": "한글\n1yn?", "answer": "확인했어요. <img src=x onerror=bad()>"}]
        assert not p.ctb_keys and not p.help_repairs
        p.once("dialog", lambda d: d.accept())
        p.locator("#tech-reset").click()
        p.wait_for_selector("#tech-welcome")
        assert p.locator(".tech-answer").count() == 0


def test_blocked_send_keeps_draft_and_repairs_only_on_click():
    with open_board() as p:
        mock_help(p)
        prompts = []
        def block(route):
            prompts.append(route.request.post_data_json)
            route.fulfill(status=409, json={"reason": "copy_mode", "message": "전송 보류"})
        p.route("**/api/sessions/*/prompt", block)
        console(p)
        q = p.locator(".con-input")
        q.fill("아직 보내지 않은 글")
        q.press("Enter")
        p.locator('button:has-text("기술 도움 열기")').click()
        p.wait_for_selector("#tech-repair")
        assert q.input_value() == "아직 보내지 않은 글"
        assert not p.help_repairs
        p.locator("#tech-repair").click()
        p.wait_for_selector("#tech-condition:has-text('해제했습니다')")
        assert p.help_repairs == [("claude_alpha", {"pane": "%43"})]
        assert p.locator("#tech-repair").is_hidden()
        p.locator("#tech-close").click()
        assert q.input_value() == "아직 보내지 않은 글"
        assert not p.ctb_keys and not p.help_questions
        assert prompts == [{"text": "아직 보내지 않은 글"}]
        assert p.locator('#ctb-console [role=status]').first.inner_text().startswith("복사 모드 해제됨")


def test_board_picker_keeps_late_responses_and_drafts_in_their_own_chat():
    with open_board() as p:
        mock_help(p)
        p.evaluate("window.ctbQueueOf = {claude_alpha: 1}")
        p.locator("#btn-tech-help").click()
        target = p.locator("#tech-session")
        assert target.input_value() == ""
        assert "★1" in target.inner_text()
        q = p.locator("#tech-question")
        p.locator(".tech-prompts button").first.click()
        assert "입력" in q.input_value() and not p.help_questions
        q.fill("기다림")
        q.press("Enter")
        p.wait_for_selector(".tech-pending")
        q.fill("다음 질문")
        assert p.locator("#tech-send").is_disabled()
        target.select_option("claude_alpha")
        p.wait_for_selector("#tech-repair")
        assert not q.input_value()
        q.fill("알파용")
        p.help_held.pop().fulfill(json={"answer": "전체 도움 답변"})
        p.wait_for_timeout(120)
        assert p.locator(".tech-answer").count() == 0
        target.select_option("")
        p.wait_for_selector(".tech-answer")
        assert q.input_value() == "다음 질문"
        assert p.help_questions == [{"question": "기다림", "session": None, "history": []}]
        target.select_option("claude_alpha")
        assert q.input_value() == "알파용"
        assert not p.help_repairs
        p.locator("#tech-close").click()
        assert not p.evaluate("window.ctbConsole.isOpen()")


def test_upstream_failed_keeps_question_for_retry():
    with open_board() as p:
        mock_help(p)
        p.help_fail = True
        console(p, "claude_beta")
        help_window(p)
        q = p.locator("#tech-question")
        q.fill("질문이 사라지지 않게")
        q.press("Enter")
        p.wait_for_selector("#tech-error")
        assert q.input_value() == "질문이 사라지지 않게"
        p.help_fail = False
        p.locator("#tech-send").click()
        p.wait_for_selector(".tech-answer")
        assert p.help_questions[0] == p.help_questions[1]
        assert not p.ctb_keys and not p.help_repairs


@pytest.mark.parametrize("width,height,theme", [
    (320, 568, "light"), (390, 844, "dark"), (680, 380, "parchment"),
])
def test_compact_touch_layout(width, height, theme):
    with open_board(theme=theme, touch=True) as p:
        mock_help(p)
        p.set_viewport_size({"width": width, "height": height})
        console(p)
        help_window(p)
        p.wait_for_selector("#tech-repair")
        assert p.evaluate("""['#ctb-console', '#ctb-tech-help', '.tech-scroll', '#tech-form'].every(s => {
          const el = document.querySelector(s); return el.scrollWidth <= el.clientWidth + 1;
        })""")
        box = p.locator("#ctb-tech-help").bounding_box()
        assert box["x"] >= 0 and box["y"] + box["height"] <= height
        p.locator("#tech-question").fill("휴대폰에서도 되나요?")
        p.locator("#tech-send").tap()
        p.wait_for_selector(".tech-answer")
        p.locator("#tech-close").tap()
        assert p.locator("#ctb-console").is_visible()


def test_direct_link_works_before_first_sessions_and_reply_badge_returns_to_work():
    with open_board(land=True, query="board=1#tech-help") as p:
        mock_help(p)
        p.wait_for_selector("#ctb-tech-help[open]")
        p.wait_for_function("document.getElementById('tech-session').options.length > 1")
        assert not p.evaluate("window.ctbConsole.isOpen()")
        p.locator(".tech-prompts button").nth(0).click()
        p.locator(".tech-prompts button").nth(1).click()
        assert p.locator("#tech-question").input_value().startswith("답변이 멈췄어요")
        p.locator("#tech-question").fill("기다림")
        p.locator("#tech-question").press("Enter")
        p.wait_for_selector(".tech-pending")
        p.locator("#tech-close").click()
        p.help_held.pop().fulfill(json={"answer": "나중에 도착한 답변"})
        p.wait_for_selector("#btn-tech-help[data-help-unread]")
        assert not p.locator("#ctb-tech-help").is_visible()
        p.locator("#btn-tech-help").click()
        p.wait_for_selector(".tech-answer")
        assert not p.locator("#btn-tech-help[data-help-unread]").count()


def test_key_block_and_stale_repair_do_not_send_into_another_pane():
    with open_board() as p:
        mock_help(p)
        console(p)
        p.route("**/api/sessions/*/key", lambda r: r.fulfill(status=409, json={"reason": "copy_mode"}))
        p.locator(".con-input").press("Enter")
        p.locator('button:has-text("기술 도움 열기")').click()
        p.wait_for_selector("#tech-repair")
        p.route("**/api/sessions/*/resume-input", lambda r: r.fulfill(
            status=409, json={"detail": "창이 바뀌었습니다."}))
        p.locator("#tech-repair").click()
        p.wait_for_selector("#tech-condition:has-text('창이 바뀌었습니다')")
        assert p.locator("#tech-repair").is_hidden()
        p.locator("#tech-check").click()
        p.wait_for_selector("#tech-repair")
        assert not p.help_questions and not p.help_repairs
