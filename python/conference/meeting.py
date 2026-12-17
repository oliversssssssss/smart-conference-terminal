"""Small, invite-only LAN meeting. One AV04 capture, multiple browser participants."""
import asyncio
import datetime as dt
import ipaddress
import json
from pathlib import Path
from queue import Queue, Full
import secrets
import ssl
from tempfile import TemporaryDirectory
from threading import Thread, Event
import time

from aiohttp import web, WSMsgType
import cv2
import numpy as np
from scipy.signal import butter, sosfilt

ASSETS = Path(__file__).with_name("room")
LIMIT = 6


def local_ip(ip):
    address = ipaddress.IPv4Address(ip)
    return address.is_loopback or any(address in ipaddress.ip_network(net)
            for net in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))


def certificate(ip):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "AV04 LAN")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now-dt.timedelta(minutes=10)).not_valid_after(now+dt.timedelta(days=2))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(ip))]), False)
            .sign(key, hashes.SHA256()))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    with TemporaryDirectory() as folder:
        pem = Path(folder)/"room.pem"
        pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM)+key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        ctx.load_cert_chain(str(pem))
    return ctx, cert.fingerprint(hashes.SHA256()).hex().upper()


class Room:
    def __init__(self, ip, port=8843):
        if not local_ip(ip):
            raise ValueError("请选择局域网 IPv4 地址")
        self.ip, self.port = ip, port
        self.token = secrets.token_urlsafe(24)
        self.admin = secrets.token_urlsafe(24)
        self.clients = {}
        self.guests = 0
        self.ready, self.closed = Event(), Event()
        self.error = None
        self.muted = False
        self.images = Queue(1)
        self.sound = Queue(12)
        self.last = -1.
        self.thread = Thread(target=self.run, daemon=True, name="AV04-room")

    def start(self):
        self.thread.start()

    def stop(self):
        self.closed.set()

    def video(self, frame):
        now = time.monotonic()
        if now-self.last >= .075 and not self.images.full():
            self.last = now
            self.images.put_nowait(frame)

    def audio(self, pcm):
        if not self.muted:
            try:
                self.sound.put_nowait(pcm[:,0].copy())
            except Full:
                pass

    def run(self):
        try:
            asyncio.run(self.serve())
        except Exception as exc:
            self.error = str(exc)
        finally:
            self.closed.set()
            self.ready.set()

    async def serve(self):
        context, self.fingerprint = certificate(self.ip)
        app = web.Application(client_max_size=256*1024)
        app.router.add_get("/room", self.join)
        app.router.add_get("/", self.index)
        app.router.add_get("/mic.js", self.index)
        runner = web.AppRunner(app, access_log=None, shutdown_timeout=1.)
        await runner.setup()
        try:
            # A separate loopback site lets HQ monitor guests without exposing admin credentials.
            lan = web.TCPSite(runner, self.ip, self.port, ssl_context=context)
            await lan.start()
            self.port = runner.addresses[0][1]
            self.lan_origin = f"https://{self.ip}:{self.port}"
            self.invite = self.lan_origin+"/#"+self.token
            monitor = web.TCPSite(runner,"127.0.0.1",0)
            await monitor.start()
            self.local_origin = f"http://127.0.0.1:{runner.addresses[-1][1]}"
            self.monitor = self.local_origin+"/#"+self.admin
            self.ready.set()
            filt = butter(3,[120,7200],btype="bandpass",fs=48000,output="sos")
            state = np.zeros((len(filt),2))
            while not self.closed.is_set():
                while not self.sound.empty():
                    block = self.sound.get_nowait()
                    filtered, state = sosfilt(filt, block, zi=state)
                    if not self.muted and self.guests:
                        pcm = np.clip(filtered[::3]*6,-32768,32767).astype("<i2")
                        self.broadcast(bytes((0,2))+pcm.tobytes(), exclude=0)
                if not self.images.empty():
                    frame = self.images.get_nowait()
                    if self.clients:
                        ok, jpeg = cv2.imencode(".jpg", cv2.resize(frame,(960,540)),
                                                [cv2.IMWRITE_JPEG_QUALITY,76])
                        if ok:
                            self.broadcast(bytes((0,1))+jpeg.tobytes())
                await asyncio.sleep(.008)
        finally:
            for ws, _, _ in list(self.clients.values()):
                await ws.close(code=1001)
            await runner.cleanup()

    async def index(self, request):
        file = "mic.js" if request.path=="/mic.js" else "index.html"
        return web.Response(body=(ASSETS/file).read_bytes(),
                            content_type="application/javascript" if file=="mic.js" else "text/html",
                            headers={"Cache-Control":"no-store","Referrer-Policy":"no-referrer",
                                     "X-Frame-Options":"DENY","X-Content-Type-Options":"nosniff"})

    def broadcast(self, message, exclude=None):
        for i, (_,queue,_) in self.clients.items():
            if i == exclude:
                continue
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(message)

    def roster(self):
        self.guests = sum(i!=0 for i in self.clients)
        users = {0:"母公司总部"}
        users.update({i:name for i,(_,_,name) in self.clients.items() if i})
        self.broadcast(json.dumps({"members":users}))

    async def writer(self, ws, queue):
        while True:
            packet = await queue.get()
            send = ws.send_str if isinstance(packet,str) else ws.send_bytes
            await asyncio.wait_for(send(packet),3.)

    async def join(self, request):
        local = not request.secure
        origin = self.local_origin if local else self.lan_origin
        if request.headers.get("Origin") != origin or request.host != origin.split("//")[1]:
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(heartbeat=15, max_msg_size=180000, compress=False)
        await ws.prepare(request)
        try:
            hello = json.loads(await ws.receive_str(timeout=6))
            key, name = hello["key"], str(hello["name"]).strip()[:18]
            if not isinstance(key,str) or not secrets.compare_digest(key,self.admin if local else self.token):
                raise ValueError()
        except (ValueError, KeyError, TypeError, asyncio.TimeoutError):
            await ws.close(code=4001)
            return ws
        slot = 0 if local else next((i for i in range(1,LIMIT+1) if i not in self.clients), None)
        if slot is None or slot in self.clients:
            await ws.close(code=4002)
            return ws
        queue = asyncio.Queue(14)
        self.clients[slot] = ws,queue,name or f"分公司 {slot}"
        queue.put_nowait(json.dumps({"id":slot}))
        self.roster()
        sender = asyncio.create_task(self.writer(ws,queue))
        sender.add_done_callback(lambda task: asyncio.create_task(ws.close()) if not ws.closed else None)
        second, count, images = time.monotonic(), 0, 0
        try:
            async for msg in ws:
                if msg.type != WSMsgType.BINARY or not slot or not msg.data:
                    break
                now = time.monotonic()
                if now-second >= 1.:
                    second, count, images = now,0,0
                count += 1
                if count > 100:
                    break
                kind, body = msg.data[0], msg.data[1:]
                if kind==1 and body.startswith(b"\xff\xd8"):
                    images += 1
                    if images>16:
                        continue
                elif kind==2 and len(body)==640:
                    pass
                elif kind==3 and not body:
                    pass
                else:
                    break
                self.broadcast(bytes((slot,))+msg.data, exclude=slot)
        finally:
            self.clients.pop(slot,None)
            self.roster()
            sender.cancel()
            await asyncio.gather(sender,return_exceptions=True)
            await ws.close()
        return ws
