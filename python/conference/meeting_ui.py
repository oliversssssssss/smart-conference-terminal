"""Operator controls for the optional LAN room."""
import socket
import tkinter as tk
from tkinter import ttk
import webbrowser

import psutil
import qrcode
from PIL import ImageTk

from .meeting import Room, local_ip


def interfaces():
    choices = []
    for name, items in psutil.net_if_addrs().items():
        for addr in items:
            if addr.family == socket.AF_INET and local_ip(addr.address) and not addr.address.startswith("127."):
                choices.append((name,addr.address))
    return sorted(choices, key=lambda row: any(s in row[0].lower() for s in ("vmware","virtual","vpn","wsl")))


class MeetingPanel:
    def __init__(self, app):
        self.app = app
        self.window = self.server = None
        self.attached = None
        self.previous = None

    def show(self):
        if self.window:
            self.window.deiconify()
            self.window.lift()
            return
        win = self.window = tk.Toplevel(self.app.root, bg="#15181d")
        win.title("AV04  ·  局域网会议")
        win.protocol("WM_DELETE_WINDOW", win.withdraw)
        panel = ttk.Frame(win, padding=18)
        panel.pack(fill="both",expand=True)
        ttk.Label(panel,text="母公司总部   /   局域网会议",font=("Microsoft YaHei UI",15,"bold")).pack(anchor="w")
        ttk.Label(panel,text="选择同一局域网的网卡。开启后，与会者将收到总部画面和 CH0 声音。").pack(pady=6)
        self.ips = interfaces()
        self.net = ttk.Combobox(panel,state="readonly",width=48,values=[f"{n}   {ip}" for n,ip in self.ips])
        self.net.pack(fill="x")
        if self.ips:
            self.net.current(0)
        row = ttk.Frame(panel)
        row.pack(fill="x",pady=10)
        self.start = ttk.Button(row,text="开启会议",style="Start.TButton",command=self.toggle)
        self.start.pack(side="left")
        self.monitor = ttk.Button(row,text="查看分会场",command=self.open_monitor,state="disabled")
        self.monitor.pack(side="left",padx=6)
        self.mute = tk.BooleanVar(value=False)
        ttk.Checkbutton(row,text="总部静音",variable=self.mute,command=self.apply_mute).pack(side="left")
        self.status = tk.StringVar(value="先启动采集。关闭此面板不会结束会议，停止采集时会议结束。")
        ttk.Label(panel,textvariable=self.status,wraplength=465).pack(anchor="w")
        self.qr = ttk.Label(panel)
        self.qr.pack(pady=6)
        self.link = tk.StringVar()
        ttk.Entry(panel,textvariable=self.link,state="readonly",width=53).pack(fill="x")
        self.copy = ttk.Button(panel,text="复制分公司邀请链接",command=self.copy_link,state="disabled")
        self.copy.pack(pady=6)
        self.cert = tk.StringVar()
        ttk.Label(panel,textvariable=self.cert,wraplength=465).pack(anchor="w")
        ttk.Label(panel,text="仅把邀请链接发给参会者。建议佩戴耳机避免回声。\n自签名证书请核对指纹。F9 只录总部节目，不录分会场。").pack(anchor="w")
        win.after(250,self.refresh)

    def copy_link(self):
        self.window.clipboard_clear()
        self.window.clipboard_append(self.link.get())

    def open_monitor(self):
        if self.server and self.server.ready.is_set() and not self.server.error:
            webbrowser.open(self.server.monitor)

    def apply_mute(self):
        if self.server:
            self.server.muted = self.mute.get()

    def toggle(self):
        if self.server:
            self.stop()
            return
        e = self.app.engine
        if not e or not e.video or not e.audio or self.net.current()<0:
            self.status.set("请先启动音视频采集并选择可用的局域网网卡。")
            return
        if self.previous and self.previous.thread.is_alive():
            self.status.set("上一场会议正在关闭，请稍后重试。")
            return
        s = self.server = Room(self.ips[self.net.current()][1])
        self.apply_mute()
        self.status.set("正在建立加密会议…")
        self.net.configure(state="disabled")
        self.start.configure(text="结束会议")
        s.start()

    def refresh(self):
        s = self.server
        if s and s.ready.is_set():
            if s.closed.is_set() or s.error:
                self.stop()
                self.status.set(f"会议已关闭 · {s.error or '连接中断'}")
            elif self.app.engine:
                if not self.attached:
                    self.attached = self.app.engine
                    self.attached.meeting = s
                    self.link.set(s.invite)
                    qr = qrcode.QRCode(box_size=5,border=4)
                    qr.add_data(s.invite)
                    self.image = ImageTk.PhotoImage(qr.make_image().convert("RGB"))
                    self.qr.configure(image=self.image)
                    self.cert.set("本场证书 SHA-256\n"+s.fingerprint[:32]+"\n"+s.fingerprint[32:])
                    self.copy.configure(state="normal")
                    self.monitor.configure(state="normal")
                    self.app.room_btn.configure(text="会议中 · 管理")
                    self.open_monitor()
                self.status.set(f"会议中  ·  {s.guests} 个分会场在线  ·  同网设备扫码加入")
            else:
                self.stop()
        self.window.after(350,self.refresh)

    def stop(self):
        if self.server:
            self.server.stop()
            self.previous = self.server
            self.server = None
        if self.attached:
            self.attached.meeting = None
            self.attached = None
        self.status.set("会议已结束，原邀请链接失效。")
        self.app.room_btn.configure(text="局域网会议")
        self.net.configure(state="readonly")
        self.start.configure(text="开启会议")
        self.link.set("")
        self.cert.set("")
        self.qr.configure(image="")
        self.copy.configure(state="disabled")
        self.monitor.configure(state="disabled")
