"""Request percentages survive polling, sorting, filters and small screens."""
import pytest

from live_board import open_board
from test_reading_live import ALPHA, RULE, mock, turn


@pytest.mark.parametrize("width,height", [(1360,859),(390,844),(320,570),(600,365)])
def test_list_progress_updates_without_reopening_or_resetting_filter(width, height):
    with open_board(touch=width<=600) as p:
        p.set_viewport_size(dict(width=width,height=height))
        work=turn("w",["진행량 모름","검사 진행"])
        work["requests"][-1]["progress"] = dict(stage="실행 단계",done=3,total=8,percent=37,ratio=True)
        mock(p, ALPHA+[work])
        p.locator(".cr-history").click()
        assert p.locator(".cr-overview strong").inner_text() == "50%"
        assert p.locator(".cr-overview span").inner_text() == "답변 도착 2 / 4"
        assert p.locator(".cr-progress b").all_inner_texts() == ["37%","100%","100%"]
        assert p.locator(".cr-progress progress:not([value])").count()==1
        assert "실행 단계 3/8" in p.locator(".cr-progress").first.inner_text()
        assert p.locator("#cr-side").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
        assert p.locator(".cr-rows").evaluate("e=>e.clientHeight>40 && e.scrollWidth<=e.clientWidth+1")
        p.locator('[data-filter=running]').click()
        assert p.locator(".cr-entry").count()==2
        p.locator(".cr-order button").click()
        assert "집계 중" in p.locator(".cr-entry").first.inner_text()
        work["requests"][-1]["progress"].update(done=6,percent=75)
        p.version+=1
        p.wait_for_function("document.querySelector('.cr-progress b')?.textContent==='75%'",timeout=12000)
        assert p.locator(".cr-entry").count()==2
        assert p.locator(".cr-overview strong").inner_text()=="50%"
        p.read_turns["claude_alpha"][-1]=turn("w",["진행량 모름","검사 진행"],"완료")
        p.version+=1
        p.wait_for_function("document.querySelector('.cr-overview strong').textContent==='100%'",timeout=12000)
        assert p.locator(".cr-entry").count()==0
        assert not p.ctb_keys


def test_screen_only_progress_is_limited_to_the_current_request():
    with open_board() as p:
        mock(p,[],log="\n".join(["❯ 진행: 1/5","","● 진행[검토]: 4/5",RULE,"❯ ",RULE]))
        p.locator(".cr-history").click()
        assert p.locator(".cr-progress b").all_inner_texts()==["80%"]
        assert p.locator(".cr-overview strong").inner_text()=="0%"
