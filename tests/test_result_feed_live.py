"""The real console with a dynamic feed. The fixture blocks external requests."""
import base64
import json
from pathlib import Path
from urllib.parse import urlparse,parse_qs

import pytest
from live_board import open_board

PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')


def card(i,kind="image"):
    return {"id":str(i),"kind":kind,"title":"결과 "+str(i),"origin":"file","time":1797210000000+i*1000}


def mock(page,items, image=PNG):
    def reply(route):
        p=urlparse(route.request.url)
        who,_,*rest=p.path.split("/")[3:]
        query=parse_qs(p.query)
        assert route.request.headers["x-ctb-secret"]=="test-token"
        if who=="claude_beta":
            return route.fulfill(status=200,json={"items":[],"revision":"empty"})
        if not rest:
            rev=str(len(items))
            if query.get("since")==[rev]:
                return route.fulfill(status=204)
            return route.fulfill(status=200,json={"items":items,"revision":rev})
        item=next(x for x in items if x["id"]==rest[0])
        if item["kind"]=="table":
            return route.fulfill(status=200,json={"rows":[["지표","약물","값"],
                ["길이","C1","20"],["폭","B2","10"],["면적","<img src=x onerror=bad()>","3"]]})
        return route.fulfill(status=200,body=image,content_type="image/png",headers={"X-Result-Pages":"4"})
    page.route("**/api/sessions/*/results**",reply)
    page.evaluate("window.ctbConsole.open('claude_alpha')")
    page.set_default_timeout(6700)


def test_live_image_table_and_new_results_while_browsing():
    with open_board() as p:
        items=[card(1)]
        mock(p,items)
        p.wait_for_selector(".rf-port img")
        assert p.locator(".rf-prev").is_disabled()
        assert p.locator(".rf-next").is_disabled()
        assert p.locator(".con-well").bounding_box()["x"] < p.locator(".rf-panel").bounding_box()["x"]
        p.locator(".con-input").fill("입력 중인 메시지")
        items.append(card(2,"table"))
        p.wait_for_selector(".rf-search")
        assert p.locator(".con-input").input_value()=="입력 중인 메시지"
        assert p.locator(".rf-table-scroll img").count()==0
        p.locator(".rf-search").fill("B2")
        assert p.locator(".rf-table-scroll tbody tr").count()==1
        p.locator(".rf-prev").click()
        p.wait_for_selector(".rf-port img")
        items.append(card(3,"pdf"))
        p.wait_for_function("document.querySelector('.rf-index').textContent==='1 / 3'")
        assert p.locator(".rf-title").inner_text()=="결과 1"
        p.locator(".rf-next").click()
        p.wait_for_selector(".rf-search")
        p.locator(".rf-latest").click()
        p.wait_for_selector(".rf-page-next")
        p.locator(".rf-page-next").click()
        p.wait_for_function("document.querySelector('.rf-pages span')?.textContent==='2 / 4쪽'")
        p.locator(".rf-expand").click()
        assert p.locator(".rf-panel").bounding_box()["width"]>1100
        p.locator(".rf-expand").click()
        p.locator(".rf-filter").select_option("image")
        p.wait_for_selector(".rf-port img")
        assert p.locator(".rf-index").inner_text()=="1 / 1"
        p.locator(".rf-latest").click()
        p.wait_for_selector(".rf-pages")
        p.locator(".rf-close").click()
        assert p.locator(".rf-panel").is_hidden()
        p.locator(".rf-toggle").click()
        p.wait_for_selector(".rf-pages")
        p.evaluate("window.ctbConsole.open('claude_beta')")
        p.wait_for_timeout(300)
        assert p.locator(".rf-panel").is_hidden()
        assert p.locator(".rf-stage img").count()==0
        p.evaluate("window.ctbConsole.open('claude_alpha')")
        p.wait_for_selector(".rf-pages")
        assert p.locator(".con-input").input_value()=="입력 중인 메시지"


def test_auto_open_and_stop_auto():
    with open_board(theme="dark") as p:
        items=[]
        mock(p,items)
        p.wait_for_timeout(300)
        assert p.locator(".rf-panel").is_hidden()
        items.append(card(1,"table"))
        p.wait_for_selector(".rf-search")
        p.locator(".rf-auto input").uncheck()
        p.locator(".rf-close").click()
        items.append(card(2))
        p.wait_for_function("document.querySelector('.rf-badge').textContent==='2'")
        assert p.locator(".rf-panel").is_hidden()
        p.locator(".rf-toggle").click()
        p.locator(".rf-auto input").check()
        p.wait_for_selector(".rf-port img")
        p.locator(".rf-close").click()
        items.append(card(3,"table"))
        p.wait_for_selector(".rf-search")
        assert p.locator(".rf-index").inner_text()=="3 / 3"


def test_compact_layout_and_resize():
    with open_board(theme="parchment",touch=True) as p:
        p.set_viewport_size({"width":390,"height":844})
        mock(p,[card(1),card(2,"table")])
        p.wait_for_selector(".rf-search")
        a=p.locator(".rf-panel").bounding_box()
        t=p.locator(".con-well").bounding_box()
        assert a["y"]>t["y"] and a["x"]+a["width"]<=391
        assert a["height"]>150
        assert p.locator(".rf-panel").evaluate("el=>el.scrollWidth<=el.clientWidth+1")
        p.locator(".rf-expand").tap()
        p.wait_for_selector(".rf-filter")
        p.locator(".rf-prev").tap()
        p.wait_for_selector(".rf-port img")
        p.locator(".rf-expand").tap()
        p.set_viewport_size({"width":1400,"height":900})
        split=p.locator(".rf-split").bounding_box()
        before=p.locator(".rf-panel").bounding_box()["width"]
        p.mouse.move(split["x"]+6,split["y"]+12)
        p.mouse.down()
        p.mouse.move(split["x"]-76,split["y"]+12,steps=5)
        p.mouse.up()
        assert p.locator(".rf-panel").bounding_box()["width"]>before+55


def test_pausing_auto_keeps_latest_button_and_image_keyboard():
    with open_board() as p:
        items=[card(1)]
        mock(p,items)
        p.wait_for_selector(".rf-port img")
        p.locator(".rf-auto input").uncheck()
        items.append(card(2))
        p.wait_for_function("document.querySelector('.rf-index').textContent==='1 / 2'")
        assert p.locator(".rf-latest").is_enabled()
        p.locator(".rf-latest").click()
        p.wait_for_function("document.querySelector('.rf-index').textContent==='2 / 2'")
        p.locator(".rf-prev").press("ArrowLeft")
        assert p.locator(".rf-index").inner_text()=="1 / 2"
        p.locator(".rf-next").press("ArrowRight")
        assert p.locator(".rf-index").inner_text()=="2 / 2"
