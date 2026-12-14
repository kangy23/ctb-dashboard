import pytest
from live_board import open_board
from test_new_session_agent_live import SHEET, CODEX, open_sheet, pick_first, press_start


@pytest.mark.parametrize("width,agent", [(1280,"codex"),(390,"claude"),(320,"shell")])
def test_choose_no_project_after_worktree(width,agent):
    with open_board() as p:
        p.set_default_timeout(4500)
        p.set_viewport_size(dict(width=width,height=650))
        open_sheet(p)
        pick_first(p)
        p.click(SHEET+" button:has-text('새로 만들기')")
        p.keyboard.type("feature")
        p.locator('[data-project-mode=unassigned]').click()
        assert not p.locator("#new-session-projects").is_visible()
        assert "feature" not in p.locator(SHEET).inner_text()
        mode=p.locator("[data-project-mode=unassigned]")
        assert mode.get_attribute("aria-pressed")=="true"
        assert mode.evaluate("e=>e.getBoundingClientRect().right<=innerWidth && e.scrollWidth<=e.clientWidth+1")
        body=dict(unassigned=True,git_init=False)
        if agent=="codex":
            p.click(CODEX)
            body["agent"]="codex"
            assert "Codex가 제목" in p.locator(SHEET).inner_text()
        elif agent=="shell":
            p.check("#new-session-shell")
            body["shell"]=True
            assert "분류하지 않습니다" in p.locator(SHEET).inner_text()
        else:
            assert "Claude가 제목" in p.locator(SHEET).inner_text()
        press_start(p)
        assert p.ctb_created==[body]
