import pytest
from live_board import open_board
from test_tech_help_live import mock_help, console, help_window


@pytest.mark.parametrize("width",[1440,390,320])
def test_edit_ai_manual_undo_and_draft_isolation(width):
    with open_board(touch=width<600) as p:
        p.set_viewport_size(dict(width=width,height=650))
        mock_help(p)
        console(p)
        editor=[]
        def open_tab(r):
            editor.append(r.request.post_data_json)
            r.fulfill(json=dict(session="codex_dashboard-edit-555aaa444a",agent="codex"))
        p.route("**/api/tech-help/editor",open_tab)
        p.locator(".con-input").fill("작업 중인 초안")
        help_window(p)
        box=p.locator("#tech-question")
        box.fill("증상")
        box.press("Enter")
        p.wait_for_selector(".tech-answer")
        p.locator("[data-tech-provider=codex]").click()
        assert not p.locator("#tech-share input").is_checked()
        p.locator("#tech-edit").click()
        p.wait_for_selector("[data-appearance=theme]")
        assert p.locator("#ctb-tech-help").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
        p.locator("[data-appearance=theme]").select_option("parchment")
        assert p.evaluate("localStorage.ctb_theme")=="parchment"
        p.locator("[data-appearance=size]").select_option("larger")
        assert p.locator(".con-well").evaluate("e=>getComputedStyle(e).fontSize")=="20px"
        p.locator("#tech-undo").click()
        assert not p.locator("html[data-ctb-size]").count()
        def update(r):
            data=r.request.post_data_json
            assert data["model"]=="codex" and not data["history"]
            assert data["edit"] and data["appearance"]["theme"]=="parchment"
            assert "작업 중" not in str(data)
            r.fulfill(json={"answer":"원하는 변경입니다.","changes":{"size":"large","answer":"green"}})
        p.route("**/api/tech-help",update)
        box.fill("크고 초록색으로")
        box.press("Enter")
        p.wait_for_selector("html[data-ctb-answer=green][data-ctb-size=large]",state="attached")
        assert p.locator('.tech-demo').evaluate("e=>getComputedStyle(e).fontSize")=="17px"
        assert p.locator(".con-input").input_value()=="작업 중인 초안"
        p.locator("#tech-undo").click()
        assert not p.locator("html[data-ctb-answer]").count()
        box.fill("새 기능을 추가해 주세요")
        p.locator("#tech-editor").click()
        p.wait_for_function("ctbConsole._state.session==='codex_dashboard-edit-555aaa444a'")
        assert editor==[{"model":"codex"}]
        assert p.locator(".con-input").input_value().endswith("새 기능을 추가해 주세요")
        assert not p.ctb_keys and not p.ctb_posted
        console(p)
        assert p.locator(".con-input").input_value()=="작업 중인 초안"


def test_help_provider_and_display_survive_reload():
    with open_board() as p:
        mock_help(p)
        p.locator("#btn-tech-help").click()
        p.locator("[data-tech-provider=codex]").click()
        p.locator("#tech-question").fill("질문")
        p.locator("#tech-send").click()
        p.wait_for_selector(".tech-answer")
        assert p.help_questions[0]["model"]=="codex"
        p.locator("#tech-edit").click()
        p.locator("[data-appearance=side]").select_option("wide")
        p.reload(wait_until="domcontentloaded")
        p.locator("#btn-tech-help").click()
        p.wait_for_selector("html[data-ctb-side=wide]")
        assert p.locator("[data-tech-provider=codex]").get_attribute("aria-pressed")=="true"
        assert not p.locator(".tech-answer").count()
