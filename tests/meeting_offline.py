"""Loopback browser integration. No LAN bind, physical devices or external media."""
import json
from pathlib import Path
from threading import Thread, Event
import time

import numpy as np
from playwright.sync_api import sync_playwright
from conference.meeting import Room
from conference.layout import dual_view
from conference.core import Track


def feed(room, done):
    frame = np.zeros((360,640,3),np.uint8)
    frame[:,:320] = (40,45,210)
    frame[:,320:] = (46,190,35)
    programme, _ = dual_view(frame,Track(1,(.72,.3,.1,.2),0))
    audio = np.zeros((960,8),np.int16)
    audio[:,0] = 1000*np.sin(2*np.pi*500*np.arange(960)/48000)
    while not done.wait(.02):
        room.video(programme)
        room.audio(audio)


def run():
    room = Room("127.0.0.1",0)
    room.start()
    assert room.ready.wait(6) and not room.error,room.error
    done = Event()
    thread = Thread(target=feed,args=(room,done),daemon=True)
    thread.start()
    errors = []
    result = {"loopback":True,"media":"synthetic"}
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge",headless=True,args=[
                "--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream",
                "--mute-audio","--no-proxy-server"])
            def open_page(url,name):
                context=browser.new_context(ignore_https_errors=True,
                    viewport={"width":390 if name=="B" else 1260,"height":800})
                page=context.new_page()
                page.set_default_timeout(6500)
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.goto(url)
                if name:
                    page.fill("#name",name)
                page.click("#join")
                return page
            host=open_page(room.monitor,"")
            a=open_page(room.invite,"A")
            b=open_page(room.invite,"B")
            invalid=open_page(room.lan_origin+"/#bad","X")
            invalid.wait_for_function("document.querySelector('#notice').textContent.includes('无效')")
            result["denied_bad_key"]=True
            for page in [host,a,b]:
                page.wait_for_function("tiles.size===3 && tiles.get('0').last>0")
                assert page.evaluate("""() => {
                    const c=tiles.get('0').canvas.getContext('2d')
                    return c.getImageData(100,250,1,1).data[0]>140 &&
                           c.getImageData(800,250,1,1).data[1]>140
                }""")
            result["hq_dual_received"]=True
            for page in [a,b]:
                page.wait_for_function("tiles.get('0').next>0")
                page.click("#camera")
                page.click("#mic")
            for page in [host,a,b]:
                page.wait_for_function("[...tiles.values()].every(t=>t.last>0)")
                page.wait_for_function("[...tiles].every(([n,t])=>n==='0'|| +n===id||t.next>0)")
            result.update(guests=room.guests,guest_video=True,guest_audio_scheduled=True)
            host.locator("#side .tile").first.click()
            assert host.locator("#stage span").first.inner_text().startswith("A")
            host.click("#home")
            a.click("#mic")
            a.click("#camera")
            host.wait_for_function("tiles.get('1').last===0")
            b.click("#leave")
            host.wait_for_function("tiles.size===2")
            result.update(camera_off=True,leave=True,pin_hq=True)
            room.stop()
            a.wait_for_function("document.querySelector('#call').hidden")
            result["ended"]=True
            browser.close()
    finally:
        done.set()
        room.stop()
        room.thread.join(5)
        thread.join(2)
    assert not room.thread.is_alive() and not errors and not room.error,(errors,room.error)
    print(result)
    out=Path("results/av04/meeting_offline.json")
    out.parent.mkdir(exist_ok=True,parents=True)
    out.write_text(json.dumps(result,indent=2)+"\n",encoding="utf8")


if __name__=="__main__":
    run()
