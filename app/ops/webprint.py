"""Microsoft Edge'i görünmez (headless) çalıştırıp DevTools protokolüyle PDF yazdırır."""
from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from ..core import ToolError, safe_name
from ..utils import PAGE_SIZES


def find_browser() -> str | None:
    bases = [os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")]
    rels = [r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"]
    for rel in rels:
        for base in bases:
            if base and (Path(base) / rel).exists():
                return str(Path(base) / rel)
    return None


def name_from_url(url: str) -> str:
    u = urlparse(url)
    tail = [p for p in u.path.split("/") if p]
    base = u.netloc.replace("www.", "") + ("_" + tail[-1] if tail else "")
    return safe_name(base.rsplit(".", 1)[0] if tail and "." in tail[-1] else base, 80)


class _WebSocket:
    def __init__(self, url: str):
        u = urlparse(url)
        self.sock = socket.create_connection((u.hostname, u.port), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET {u.path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("WebSocket bağlantısı kapandı")
            resp += chunk
        head, rest = resp.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise ConnectionError("WebSocket el sıkışması başarısız")
        self.buf = bytearray(rest)

    def _exact(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(1 << 20)
            if not chunk:
                raise ConnectionError("WebSocket bağlantısı kapandı")
            self.buf += chunk
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def _frame(self, opcode: int, payload: bytes):
        header = bytearray([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        mask = os.urandom(4)
        header += mask
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def send(self, text: str):
        self._frame(1, text.encode("utf-8"))

    def recv(self, timeout: float) -> str:
        self.sock.settimeout(max(0.5, timeout))
        message = bytearray()
        while True:
            b1, b2 = self._exact(2)
            fin, opcode, n = b1 & 0x80, b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._exact(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._exact(8))[0]
            mask = self._exact(4) if b2 & 0x80 else None
            data = self._exact(n)
            if mask:
                data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
            if opcode == 8:
                raise ConnectionError("WebSocket kapandı")
            if opcode == 9:
                self._frame(10, data)
                continue
            if opcode in (0, 1, 2):
                message += data
                if fin:
                    return message.decode("utf-8", errors="replace")

    def close(self):
        try:
            self._frame(8, b"")
            self.sock.close()
        except OSError:
            pass


class EdgePrinter:
    def __enter__(self):
        exe = find_browser()
        if not exe:
            raise ToolError("Microsoft Edge (ya da Google Chrome) bulunamadı.")
        self.profile = tempfile.mkdtemp(prefix="dosyaaraclari_edge_")
        args = [exe, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                "--disable-extensions", "--disable-sync", "--remote-debugging-port=0",
                f"--user-data-dir={self.profile}", "about:blank"]
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        port = None
        port_file = Path(self.profile) / "DevToolsActivePort"
        deadline = time.time() + 25
        while time.time() < deadline:
            try:
                lines = port_file.read_text(errors="ignore").splitlines() if port_file.exists() else []
            except OSError:  # tarayıcı dosyayı henüz yazıyor
                lines = []
            if lines and lines[0].strip().isdigit():
                port = int(lines[0])
                break
            if self.proc.poll() is not None:
                break
            time.sleep(0.1)
        if not port:
            self.__exit__()
            raise ToolError("Tarayıcı başlatılamadı.")
        ws_url = None
        deadline = time.time() + 10
        while time.time() < deadline and not ws_url:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as r:
                    for t in json.load(r):
                        if t.get("type") == "page":
                            ws_url = t["webSocketDebuggerUrl"]
                            break
            except OSError:
                time.sleep(0.2)
        if not ws_url:
            self.__exit__()
            raise ToolError("Tarayıcıya bağlanılamadı.")
        self.ws = _WebSocket(ws_url)
        self.msg_id = 0
        self.events: list[dict] = []
        self.call("Page.enable")
        return self

    def call(self, method: str, params: dict | None = None, timeout: float = 60) -> dict:
        self.msg_id += 1
        mid = self.msg_id
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        deadline = time.time() + timeout
        while True:
            remaining = deadline - time.time()
            if remaining <= 0:
                raise ToolError("Tarayıcı zaman aşımına uğradı.")
            try:
                msg = json.loads(self.ws.recv(remaining))
            except socket.timeout as e:
                raise ToolError("Tarayıcı zaman aşımına uğradı.") from e
            if msg.get("id") == mid:
                if "error" in msg:
                    raise ToolError(f"Tarayıcı hatası: {msg['error'].get('message')}")
                return msg.get("result", {})
            if "method" in msg:
                self.events.append(msg)

    def wait_event(self, name: str, timeout: float) -> bool:
        deadline = time.time() + timeout
        while True:
            for ev in self.events:
                if ev.get("method") == name:
                    return True
            remaining = deadline - time.time()
            if remaining <= 0:
                return False
            try:
                msg = json.loads(self.ws.recv(remaining))
            except socket.timeout:
                return False
            if "method" in msg:
                self.events.append(msg)

    def print_to_pdf(self, url: str, dst: Path, paper="A4", landscape=False, background=True,
                     margin_mm=10.0, header_footer=False, wait=1.5):
        self.events.clear()
        res = self.call("Page.navigate", {"url": url})
        if res.get("errorText"):
            raise ToolError(f"Sayfa açılamadı ({res['errorText']}).")
        if not self.wait_event("Page.loadEventFired", 60):
            raise ToolError("Sayfa 60 saniyede yüklenemedi.")
        time.sleep(max(0.0, float(wait)))
        w, h = PAGE_SIZES.get(paper, PAGE_SIZES["A4"])
        m = float(margin_mm) / 25.4
        res = self.call("Page.printToPDF", {
            "landscape": bool(landscape), "printBackground": bool(background),
            "paperWidth": w / 72, "paperHeight": h / 72,
            "marginTop": m, "marginBottom": m, "marginLeft": m, "marginRight": m,
            "displayHeaderFooter": bool(header_footer), "preferCSSPageSize": False,
        }, timeout=180)
        Path(dst).write_bytes(base64.b64decode(res["data"]))

    def __exit__(self, *exc):
        ws = getattr(self, "ws", None)
        if ws:
            ws.close()
        proc = getattr(self, "proc", None)
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
        time.sleep(0.3)
        shutil.rmtree(self.profile, ignore_errors=True)
        return False
