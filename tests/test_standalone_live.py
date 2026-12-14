import pytest

from live_board import open_board


@pytest.mark.parametrize("width", [320,390,1360])
def test_first_launch_opens_session_sheet_without_clipping(width):
    with open_board(touch=width<600) as p:
        p.set_viewport_size(dict(width=width,height=720))
        p.ctb_sessions=[]
        p.reload(wait_until="domcontentloaded")
        p.wait_for_selector("#start-first")
        assert p.evaluate("document.body.scrollWidth<=innerWidth+1")
        assert p.locator("#filter-age button:visible").evaluate_all(
            "els=>els.every(e=>e.scrollWidth<=e.clientWidth+1 && e.getBoundingClientRect().right<=innerWidth+1)")
        p.locator("#start-first").click()
        p.wait_for_selector("#new-session-modal")
        p.locator("[data-project-mode=unassigned]").click()
        assert p.locator("#new-session-modal").is_visible()
        assert not p.ctb_posted and not p.ctb_keys
