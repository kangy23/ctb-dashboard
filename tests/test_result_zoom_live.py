"""Verify image and PDF navigation with real pointer events."""
import base64
import pytest
from live_board import open_board
from test_result_feed_live import mock, card


def show(p, kind="image"):
    # A generated checkerboard with known dimensions, not an external image.
    data = p.evaluate("""() => {
      const c=document.createElement('canvas'); c.width=1600; c.height=1100;
      const ctx=c.getContext('2d');
      for (let x=0;x<16;x++) for(let y=0;y<11;y++) {
        ctx.fillStyle=(x+y)%2 ? '#94b7cc' : '#cee4ed';
        ctx.fillRect(100*x,100*y,100,100);
        ctx.fillStyle='#274460'; ctx.font='23px system-ui';
        ctx.fillText(x+'·'+y,100*x+15,100*y+58);
      }
      return c.toDataURL().split(',')[1];
    }""")
    mock(p, [card(1,kind),card(2,kind)], image=base64.b64decode(data))
    p.wait_for_selector(".rf-port img")
    assert p.locator(".rf-port img").evaluate("e=>e.naturalWidth")==1600


def center(n):
    box=n.bounding_box()
    return box["x"]+box["width"]/2,box["y"]+box["height"]/2


def coord(img,pt):
    rect=img.bounding_box()
    return tuple((pt[i]-rect[key])/rect[dimension] for i,(key,dimension) in enumerate([("x","width"),("y","height")]))


def test_drag_wheel_clamp_and_reset_without_disturbing_composer():
    with open_board() as p:
        show(p)
        port=p.locator(".rf-port")
        img=port.locator("img")
        draft=p.locator(".con-input")
        draft.fill("작업 중인 초안")
        start=img.bounding_box()
        assert start["width"]<port.bounding_box()["width"]
        p.locator(".rf-zoom-in").click()
        assert img.bounding_box()["width"]==pytest.approx(start["width"]*1.25, abs=1)
        p.locator(".rf-zoom-out").click()
        assert img.bounding_box()["width"]==pytest.approx(start["width"], abs=1)
        p.locator(".rf-zoom").click()
        assert p.locator(".rf-zoom-value").inner_text()=="100%"
        before=img.bounding_box()
        assert before["width"]==1600
        a,b=center(port)
        p.mouse.move(a,b)
        p.mouse.down()
        p.mouse.move(a+75,b-41,steps=7)
        p.mouse.up()
        after=img.bounding_box()
        assert after["width"]==1600
        assert after["x"]-before["x"]==pytest.approx(75,abs=1)
        assert after["y"]-before["y"]==pytest.approx(-41,abs=1)
        pt=(a-90,b+55)
        old=coord(img,pt)
        p.mouse.move(*pt)
        p.mouse.wheel(0,-105)
        p.wait_for_function("document.querySelector('.rf-port img').getBoundingClientRect().width>1600")
        assert coord(img,pt)==pytest.approx(old,abs=.001)
        p.mouse.move(a,b)
        p.mouse.down()
        p.mouse.move(2800,1800,steps=5)
        p.mouse.up()
        rect=img.bounding_box()
        assert rect["x"]<=port.bounding_box()["x"]+1 and rect["y"]<=port.bounding_box()["y"]+1
        p.locator(".rf-fit").click()
        assert img.bounding_box()==pytest.approx(start,abs=1)
        assert draft.input_value()=="작업 중인 초안" and not p.ctb_keys


def test_resizing_keeps_manual_view_and_fits_new_item():
    with open_board(theme="dark") as p:
        show(p)
        port=p.locator(".rf-port")
        img=port.locator("img")
        port.press("1")
        port.press("ArrowRight")
        before=coord(img,center(port))
        assert before[0]>.5
        p.locator(".rf-expand").click()
        p.wait_for_timeout(110)
        assert coord(img,center(port))==pytest.approx(before,abs=.002)
        p.locator(".rf-expand").click()
        p.wait_for_timeout(130)
        assert p.locator(".rf-zoom-value").inner_text()=="100%"
        port.press("0")
        assert p.locator(".rf-fit").get_attribute("aria-pressed")=="true"
        port.press("+")
        assert p.locator(".rf-fit").get_attribute("aria-pressed")=="false"
        p.locator(".rf-prev").click()
        p.wait_for_selector(".rf-port img")
        assert p.locator(".rf-fit").get_attribute("aria-pressed")=="true"
        assert not p.ctb_keys


@pytest.mark.parametrize("width,height,kind",[(390,844,"image"),(320,670,"image"),(390,844,"pdf")])
def test_phone_touch_pan_pinch_and_controls(width,height,kind):
    with open_board(theme="parchment",touch=True) as p:
        p.set_viewport_size(dict(width=width,height=height))
        show(p,kind)
        assert p.locator(".rf-tools").evaluate("n=>n.scrollWidth<=n.clientWidth+1")
        if not p.locator(".rf-zoom-in").is_visible():
            p.locator(".rf-expand").tap()
        p.locator(".rf-zoom-in").tap()
        img=p.locator(".rf-port img")
        view=p.locator(".rf-port")
        if view.bounding_box()["height"]<95:
            p.locator(".rf-expand").tap()
            p.wait_for_timeout(120)
            p.locator(".rf-fit").tap()
        x,y=center(view)
        start=img.bounding_box()["width"]
        client=p.context.new_cdp_session(p)
        def touch(phase,points):
            client.send("Input.dispatchTouchEvent",dict(type=phase,touchPoints=[
                dict(x=a,y=b,id=i+1) for i,(a,b) in enumerate(points)]))
        touch("touchStart",[(x-16,y),(x+16,y)])
        touch("touchMove",[(x-59,y),(x+59,y)])
        touch("touchEnd",[])
        p.wait_for_timeout(80)
        assert img.bounding_box()["width"]>start*2.4
        if img.bounding_box()["width"]<width+125:
            for _ in range(4):p.locator(".rf-zoom-in").tap()
        rect=img.bounding_box()
        touch("touchStart",[(x,y)])
        touch("touchMove",[(x-30,y)])
        touch("touchEnd",[])
        p.wait_for_timeout(70)
        assert img.bounding_box()["x"]==pytest.approx(rect["x"]-30,abs=2)
        p.locator(".rf-fit").tap()
        assert img.bounding_box()["width"]<=view.bounding_box()["width"]+1
        if kind=="pdf":
            p.locator(".rf-page-next").tap()
            p.wait_for_selector(".rf-pages span:has-text('2 / 4')")
            assert p.locator(".rf-fit").get_attribute("aria-pressed")=="true"
        assert not p.ctb_keys


@pytest.mark.parametrize("width,height", [(320,570),(844,390)])
def test_short_split_still_shows_zoom_with_a_question_waiting(width,height):
    with open_board(touch=True) as p:
        p.set_viewport_size(dict(width=width,height=height))
        show(p)
        # Model a pending question arriving on the same small screen.
        p.evaluate("""()=>{
          const bar=document.querySelector('.cq-bar');
          bar.hidden=false;
          bar.querySelector('.cq-count').textContent='답할 질문 1';
        }""")
        p.wait_for_timeout(110)
        assert p.locator(".rf-port").bounding_box()["height"]>40
        initial=p.locator(".rf-port img").bounding_box()["width"]
        p.locator(".rf-zoom-in").tap()
        assert p.locator(".rf-port img").bounding_box()["width"]>initial
        p.locator(".rf-fit").tap()
        assert p.locator(".rf-port img").bounding_box()["width"]==pytest.approx(initial,abs=1)
        p.locator(".rf-expand").tap()
        p.wait_for_selector(".rf-filter")
        assert not p.ctb_keys
