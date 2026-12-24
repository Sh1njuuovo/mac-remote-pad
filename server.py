import ctypes as ct
import gzip
import hashlib
import ipaddress
import json
import math
import os
import re
import secrets
import select
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
from collections import deque
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass, field, replace
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


ROOT = Path(__file__).resolve().parent
LOOPBACK = (ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("::1/128"))
TAILSCALE = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))
PINNED = ("Antigravity", "ChatGPT", "Google Chrome")
CHAT_APPS = ("Antigravity", "ChatGPT")
AG_BRAIN = Path(os.getenv("REMOTE_PAD_ANTIGRAVITY_BRAIN", Path.home() / ".gemini/antigravity/brain"))
CODEX_DB = Path(os.getenv("REMOTE_PAD_CODEX_DB", Path.home() / ".codex/state_5.sqlite"))
INJECTED_TEXT = ("# AGENTS.md instructions", "<environment_context>", "<permissions instructions>",
                 "<INSTRUCTIONS>", "<app-context>", "<turn_aborted>", "<skill>")
CODEX_NEW = ("新聊天", "New chat", "New thread")
CODEX_SECTIONS = {"置顶": "置顶", "Pinned": "置顶", "项目": "项目", "Projects": "项目",
                  "最近": "最近", "Recent": "最近"}
CODEX_TOOLS = {"添加新项目", "展开显示", "置顶聊天", "归档聊天", "取消置顶", "插件",
               "Add new project", "Show more", "Pin chat", "Archive chat", "Unpin", "Plugins"}
STATIC = {
    "/": ("index.html", "text/html"),
    "/styles.css": ("styles.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
    "/icon.png": ("icon.png", "image/png"),
    "/manifest.json": ("manifest.json", "application/manifest+json"),
}
SCREEN_ERROR = "无法截屏，请解锁 Mac 并检查终端的屏幕录制权限。"
CONTROL_ERROR = "无法控制 Mac，请解锁并检查终端的辅助功能和自动化权限。"


def allowed_ip(address):
    ip = ipaddress.ip_address(address)
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return any(ip in network for network in LOOPBACK + TAILSCALE)


def load_pin():
    if pin := os.getenv("REMOTE_PAD_PIN"):
        return pin
    path = ROOT / ".pin"
    if path.exists():
        return path.read_text().strip()
    pin = f"{secrets.randbelow(1_000_000):06d}"
    with open(path, "x", opener=lambda name, flags: os.open(name, flags, 0o600)) as file:
        file.write(pin + "\n")
    return pin


def normalize(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError
    return max(0, min(1, value))


def screen_point(position, width, height):
    x, y = position
    return min(int(x * width), width - 1), min(int(y * height), height - 1)


class Point(ct.Structure):
    _fields_ = [("x", ct.c_double), ("y", ct.c_double)]


class Rect(ct.Structure):
    _fields_ = [("origin", Point), ("width", ct.c_double), ("height", ct.c_double)]


class Mac:
    def __init__(self):
        self.chat_cache = {}
        self.chat_lock = threading.RLock()
        cg = self.cg = ct.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cf = self.cf = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        ax = self.ax = ct.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        ptr, uint = ct.c_void_p, ct.c_uint32
        cg.CGMainDisplayID.restype = uint
        cg.CGDisplayBounds.argtypes = [uint]
        cg.CGDisplayBounds.restype = Rect
        cg.CGPreflightPostEventAccess.restype = ct.c_bool
        cg.CGPreflightScreenCaptureAccess.restype = ct.c_bool
        cg.CGEventCreateMouseEvent.argtypes = [ptr, uint, Point, uint]
        cg.CGEventCreateMouseEvent.restype = ptr
        cg.CGEventCreateScrollWheelEvent2.argtypes = [ptr, uint, uint, ct.c_int32, ct.c_int32, ct.c_int32]
        cg.CGEventCreateScrollWheelEvent2.restype = ptr
        cg.CGEventSetLocation.argtypes = [ptr, Point]
        cg.CGEventPost.argtypes = [uint, ptr]
        cg.CGSessionCopyCurrentDictionary.restype = ptr
        cf.CFStringCreateWithCString.argtypes = [ptr, ct.c_char_p, uint]
        cf.CFStringCreateWithCString.restype = ptr
        cf.CFGetTypeID.argtypes = [ptr]
        cf.CFGetTypeID.restype = ct.c_ulong
        cf.CFURLGetTypeID.restype = ct.c_ulong
        cf.CFURLGetString.argtypes = [ptr]
        cf.CFURLGetString.restype = ptr
        cf.CFStringGetTypeID.restype = ct.c_ulong
        cf.CFStringGetLength.argtypes = [ptr]
        cf.CFStringGetLength.restype = ct.c_long
        cf.CFStringGetCString.argtypes = [ptr, ct.c_char_p, ct.c_long, uint]
        cf.CFStringGetCString.restype = ct.c_bool
        cf.CFDictionaryGetValue.argtypes = [ptr, ptr]
        cf.CFDictionaryGetValue.restype = ptr
        cf.CFBooleanGetValue.argtypes = [ptr]
        cf.CFBooleanGetValue.restype = ct.c_bool
        cf.CFRelease.argtypes = [ptr]
        cf.CFRetain.argtypes = [ptr]
        cf.CFRetain.restype = ptr
        cf.CFEqual.argtypes = [ptr, ptr]
        cf.CFEqual.restype = ct.c_bool
        cf.CFArrayGetCount.argtypes = [ptr]
        cf.CFArrayGetCount.restype = ct.c_long
        cf.CFArrayGetValueAtIndex.argtypes = [ptr, ct.c_long]
        cf.CFArrayGetValueAtIndex.restype = ptr
        self.cf_true = ptr.in_dll(cf, "kCFBooleanTrue").value
        ax.AXUIElementCreateApplication.argtypes = [ct.c_int]
        ax.AXUIElementCreateApplication.restype = ptr
        ax.AXUIElementSetAttributeValue.argtypes = [ptr, ptr, ptr]
        ax.AXUIElementCopyAttributeValue.argtypes = [ptr, ptr, ct.POINTER(ptr)]
        ax.AXUIElementPerformAction.argtypes = [ptr, ptr]
        ax.AXValueGetValue.argtypes = [ptr, uint, ptr]
        ax.AXValueGetValue.restype = ct.c_bool
        self.position = (0.5, 0.5)

    @contextmanager
    def owned(self, ref):
        try:
            yield ref
        finally:
            if ref:
                self.cf.CFRelease(ref)

    def cf_string(self, text):
        return self.owned(self.cf.CFStringCreateWithCString(None, text.encode(), 0x08000100))

    def check_unlocked(self):
        with self.owned(self.cg.CGSessionCopyCurrentDictionary()) as session:
            if not session:
                raise RuntimeError("请先在 Mac 上登录。")
            with self.cf_string("CGSSessionScreenIsLocked") as key:
                locked = self.cf.CFDictionaryGetValue(session, key)
            if locked and self.cf.CFBooleanGetValue(locked):
                raise RuntimeError("请先解锁 Mac。")

    def screenshot(self, quality="clear"):
        self.check_unlocked()
        if not self.cg.CGPreflightScreenCaptureAccess():
            raise RuntimeError(SCREEN_ERROR)
        with tempfile.TemporaryDirectory() as directory:
            raw = Path(directory) / "screen.jpg"
            out = Path(directory) / "small.jpg"
            run("screencapture", "-x", "-t", "jpg", "-C", "-D", "1", str(raw))
            pixels = "960" if quality == "fast" else os.getenv("REMOTE_PAD_MAX_PX", "1440")
            jpeg = "45" if quality == "fast" else os.getenv("REMOTE_PAD_JPEG_QUALITY", "60")
            try:
                run("sips", "-Z", pixels, "-s", "formatOptions", jpeg, str(raw), "--out", str(out))
                data = out.read_bytes()
            except (OSError, subprocess.SubprocessError):
                data = b""
            if not data:
                data = raw.read_bytes()
        if not data:
            raise RuntimeError(SCREEN_ERROR)
        return data

    def mouse(self, position, lines=0):
        cg = self.cg
        if not cg.CGPreflightPostEventAccess():
            raise RuntimeError(CONTROL_ERROR)
        bounds = cg.CGDisplayBounds(cg.CGMainDisplayID())
        point = Point(*screen_point(position, int(bounds.width), int(bounds.height)))
        if lines:
            self.post(cg.CGEventCreateMouseEvent(None, 5, point, 0))
            event = cg.CGEventCreateScrollWheelEvent2(None, 1, 1, lines, 0, 0)
            if not event:
                raise RuntimeError(CONTROL_ERROR)
            cg.CGEventSetLocation(event, point)
            self.post(event)
        else:
            self.click(point)
            self.position = position

    def click(self, point):
        for kind in (5, 1, 2):  # 移动、左键按下、松开
            self.post(self.cg.CGEventCreateMouseEvent(None, kind, point, 0))

    def post(self, event):
        if not event:
            raise RuntimeError(CONTROL_ERROR)
        self.cg.CGEventPost(0, event)
        self.cf.CFRelease(event)

    def attribute(self, element, name):
        value = ct.c_void_p()
        with self.cf_string(name) as key:
            self.ax.AXUIElementCopyAttributeValue(element, key, ct.byref(value))
        return self.owned(value.value)

    def matches(self, element, name, text):
        with self.attribute(element, name) as value, self.cf_string(text) as expected:
            return value and self.cf.CFEqual(value, expected)

    def ax_position(self, element):
        point = Point()
        with self.attribute(element, "AXPosition") as position:
            if position and self.ax.AXValueGetValue(position, 1, ct.byref(point)):
                return point

    def ax_rect(self, element):
        point = self.ax_position(element)
        if not point:
            return None
        rect = Rect(point)
        with self.attribute(element, "AXSize") as size:
            if not size or not self.ax.AXValueGetValue(size, 2, ct.byref(rect, Rect.width.offset)):
                return None
        return rect

    @contextmanager
    def main_window(self, app):
        with self.attribute(app, "AXMainWindow") as main:
            if main:
                yield main
                return
        with self.attribute(app, "AXFocusedWindow") as focused:
            if focused:
                yield focused
                return
        with self.attribute(app, "AXWindows") as windows:
            if windows and self.cf.CFArrayGetCount(windows):
                yield self.cf.CFArrayGetValueAtIndex(windows, 0)
            else:
                yield None

    def is_chat_input(self, element, name):
        if name == "Antigravity":
            return self.matches(element, "AXDescription", "Message input")
        return any("和 Codex 一起工作" in self.ax_text(element, key)
                   for key in ("AXPlaceholderValue", "AXDescription"))

    def input_center(self, app, name):
        fallback = None

        def visit(element, bounds, depth):
            nonlocal fallback
            if self.matches(element, "AXRole", "AXTextArea"):
                rect = self.ax_rect(element)
                if not rect or rect.width <= 0 or rect.height <= 0:
                    return
                point = Point(rect.origin.x + rect.width / 2, rect.origin.y + rect.height / 2)
                if bounds and not (bounds.origin.x <= point.x < bounds.origin.x + bounds.width
                                   and bounds.origin.y <= point.y < bounds.origin.y + bounds.height):
                    return
                with self.attribute(element, "AXHidden") as hidden:
                    if hidden and self.cf.CFBooleanGetValue(hidden):
                        return
                if self.is_chat_input(element, name):
                    return point
                if rect.width >= 100 and rect.height >= 15 and (not fallback or point.y > fallback.y):
                    fallback = point
                return
            if depth >= 40:
                return
            with self.attribute(element, "AXChildren") as children:
                if children:
                    for index in range(self.cf.CFArrayGetCount(children)):
                        child = self.cf.CFArrayGetValueAtIndex(children, index)
                        if point := visit(child, bounds, depth + 1):
                            return point

        with self.attribute(app, "AXFocusedWindow") as focused, self.main_window(app) as main:
            if focused:
                if point := visit(focused, self.ax_rect(focused), 0):
                    return point
            if main and (not focused or not self.cf.CFEqual(main, focused)):
                if point := visit(main, self.ax_rect(main), 0):
                    return point
        return fallback

    @contextmanager
    def chat_application(self, pid, name):
        with self.owned(self.ax.AXUIElementCreateApplication(pid)) as app:
            if app and name == "Antigravity":
                with self.cf_string("AXManualAccessibility") as key:
                    self.ax.AXUIElementSetAttributeValue(app, key, self.cf_true)
            yield app

    def focus_chat(self, pid, name):
        with self.chat_application(pid, name) as app:
            if not app:
                return
            for attempt in range(2):
                if attempt:
                    time.sleep(0.15)
                with self.attribute(app, "AXFocusedUIElement") as focused:
                    if focused and self.matches(focused, "AXRole", "AXTextArea"):
                        if name == "Antigravity" or self.is_chat_input(focused, name):
                            return
                if point := self.input_center(app, name):
                    self.click(point)
                    time.sleep(0.08)
                    return

    def ax_text(self, element, name):
        cf = self.cf
        with self.attribute(element, name) as value:
            if not value:
                return ""
            kind = cf.CFGetTypeID(value)
            if kind == cf.CFURLGetTypeID():
                value = cf.CFURLGetString(value)
            elif kind != cf.CFStringGetTypeID():
                return ""
            buffer = ct.create_string_buffer(3 * cf.CFStringGetLength(value) + 1)
            if cf.CFStringGetCString(value, buffer, len(buffer), 0x08000100):
                return buffer.value.decode().strip()
            return ""

    def walk(self, element, depth=0):
        yield element
        if depth >= 40:
            return
        with self.attribute(element, "AXChildren") as children:
            if children:
                for index in range(self.cf.CFArrayGetCount(children)):
                    yield from self.walk(self.cf.CFArrayGetValueAtIndex(children, index), depth + 1)

    def press(self, element):
        with self.cf_string("AXPress") as press:
            if self.ax.AXUIElementPerformAction(element, press):
                raise RuntimeError("未能打开该对话，请刷新列表后重试。")
        return True

    def read_sidebar(self, window, result, target, current_only=False):
        projects = {}
        seen = set()
        group = None
        heading = ""
        have_page = False
        with closing(self.walk(window)) as elements:
            for element in elements:
                role = self.ax_text(element, "AXRole")
                if role == "AXWebArea" and not have_page:
                    url = urlsplit(self.ax_text(element, "AXURL"))
                    match = re.fullmatch(r"/c/([^/]+)/?", url.path)
                    project_id = parse_qs(url.query).get("project", [None])[0]
                    if url.scheme in ("http", "https") and (match or project_id):
                        have_page = True
                        result["currentId"] = match[1] if match else None
                        result["currentProjectId"] = project_id
                        if current_only and not match:
                            return
                if role not in ("AXLink", "AXButton"):
                    continue
                point = self.ax_position(element)
                if not point or point.x >= 350:
                    continue
                if role == "AXButton":
                    title = (self.ax_text(element, "AXTitle") or self.ax_text(element, "AXDescription")
                             or self.ax_text(element, "AXValue"))
                    if title and title != "Projects" and not re.fullmatch(r"Show .*More", title):
                        heading = title
                    continue

                url = urlsplit(self.ax_text(element, "AXURL"))
                project = parse_qs(url.query, keep_blank_values=True).get("project", [None])[0]
                description = self.ax_text(element, "AXDescription")
                match = re.fullmatch(r"/c/([^/]+)/?", url.path)
                if match:
                    conv_id = match[1]
                    if conv_id in seen:
                        continue
                    seen.add(conv_id)
                    if group is None:
                        group = {"id": None, "name": "默认", "conversations": []}
                        result["projects"].append(group)
                    title = description or self.ax_text(element, "AXTitle") or conv_id
                    if current_only and conv_id == result["currentId"]:
                        result["currentTitle"] = title
                        return
                    group["conversations"].append({"id": conv_id, "title": title})
                    action = ("conversation", conv_id)
                elif project and description == "New Conversation in Project":
                    if project not in projects:
                        projects[project] = {"id": project, "name": heading or project, "conversations": []}
                        result["projects"].append(projects[project])
                    group = projects[project]
                    action = ("new", project)
                elif url.path == "/" and project is None:
                    if description != "New Conversation" and self.ax_text(element, "AXTitle") != "New Conversation":
                        continue
                    result["canCreateGeneral"] = True
                    action = ("new", None)
                else:
                    continue
                heading = ""
                if action == target:
                    return self.press(element)

    def codex_buttons(self, window, refs):
        buttons = []
        for element in self.walk(window):
            if self.ax_text(element, "AXRole") != "AXButton":
                continue
            rect = self.ax_rect(element)
            if not rect or rect.origin.x >= 320:
                continue
            title = self.ax_text(element, "AXTitle")
            description = self.ax_text(element, "AXDescription")
            project = None
            for text in (title, description):
                match = re.fullmatch(r"在\s*(.+?)\s*中开始新聊天|(?:Start new chat|New chat) in (.+)", text)
                if match:
                    project = match[1] or match[2]
                    break
            title = title or description
            if project:
                if buttons and buttons[-1][1] == project:
                    buttons.pop()
            elif not title or title in CODEX_TOOLS:
                continue
            elif title not in CODEX_SECTIONS and (rect.origin.x >= 40 or rect.width < 120):
                continue
            button = refs.enter_context(self.owned(self.cf.CFRetain(element)))
            buttons.append((button, title, project))
        return buttons

    def read_codex_sidebar(self, window, result, target, current_only=False):
        title = self.ax_text(window, "AXTitle")
        result["currentTitle"] = None if title in (*CODEX_NEW, "ChatGPT", "") else title
        if current_only:
            return
        section = group = None
        with ExitStack() as refs:
            for element, label, project in self.codex_buttons(window, refs):
                if label in CODEX_SECTIONS and not project:
                    section = CODEX_SECTIONS[label]
                    group = None
                    continue
                if project and section == "项目":
                    group = {"id": "project:" + project, "name": project, "canCreate": True, "conversations": []}
                    result["projects"].append(group)
                    action = ("new", group["id"])
                elif label in CODEX_NEW:
                    result["canCreateGeneral"] = True
                    action = ("new", None)
                elif section and not project:
                    if group is None:
                        if section == "项目":
                            continue
                        group = {"id": section, "name": section, "canCreate": False, "conversations": []}
                        result["projects"].append(group)
                    conv_id = json.dumps([group["id"], label], ensure_ascii=False)
                    group["conversations"].append({"id": conv_id, "title": label})
                    if label == result["currentTitle"] and not result["currentId"]:
                        result["currentId"] = conv_id
                        result["currentProjectId"] = group["id"] if group["canCreate"] else None
                    action = ("conversation", conv_id)
                else:
                    continue
                if action == target:
                    return self.press(element)

    def cached_chat(self, key, read):
        with self.chat_lock:
            if key not in self.chat_cache or time.monotonic() >= self.chat_cache[key][0]:
                value = read()
                self.chat_cache[key] = (time.monotonic() + 1.5, value)
            return self.chat_cache[key][1]

    def conversations(self, name="Antigravity", target=None, current_only=False):
        if current_only:
            return self.cached_chat(("current", name), lambda: self.read_conversations(name, None, True))
        return self.read_conversations(name, target, False)

    def read_conversations(self, name, target, current_only):
        result = {"currentId": None, "currentProjectId": None, "canCreateGeneral": False, "projects": []}
        pid = self.cached_chat(("pid", name), lambda: chat_pid(name))
        read = self.read_sidebar if name == "Antigravity" else self.read_codex_sidebar
        if pid:
            with self.chat_application(pid, name) as app:
                for attempt in range(2):
                    if not app:
                        break
                    if attempt:
                        time.sleep(0.15)
                    with self.main_window(app) as window:
                        if window and read(window, result, target, current_only):
                            return True
                    if current_only or result["projects"]:
                        break
        if target:
            raise LookupError(f"未找到对应的 {name} 对话或新建入口，请刷新列表。")
        return result

    def transcript(self, name):
        self.check_unlocked()
        current = self.conversations(name, current_only=True)
        title = current.get("currentTitle")
        result = {"app": name, "title": title, "running": False, "activity": None,
                  "messages": [], "sourceFound": False}
        if name == "Antigravity":
            conv_id = current["currentId"]
            if not conv_id or conv_id in (".", ".."):
                return result
            logs = AG_BRAIN / conv_id / ".system_generated/logs"
            path = logs / "transcript_full.jsonl"
            if not path.is_file():
                path = logs / "transcript.jsonl"
            parse = antigravity_messages
        else:
            if not title:
                return result
            path = codex_rollout(title)
            parse = codex_messages
        if path and path.is_file():
            messages, running, activity = parse(path)
            result.update(messages=messages, running=running, activity=activity, sourceFound=True)
        return result

    def control(self, path, data):
        self.check_unlocked()
        if path in ("/api/antigravity/open", "/api/conversations/open"):
            name = "Antigravity" if path == "/api/antigravity/open" else data["app"]
            kind = data["type"]
            if name not in CHAT_APPS or kind not in ("conversation", "new"):
                raise ValueError
            if kind == "conversation":
                item = data["id"]
            elif path == "/api/antigravity/open":
                item = data["projectId"]
            else:
                item = data.get("projectId")
            if kind == "new" and item is None:
                return self.conversations(name, (kind, None))
            if not isinstance(item, str) or not item:
                raise ValueError
            return self.conversations(name, (kind, item))
        elif path == "/api/click":
            self.mouse((normalize(data["x"]), normalize(data["y"])))
        elif path == "/api/scroll":
            self.mouse(self.position, {"up": 6, "down": -6}[data["direction"]])
        elif path == "/api/activate":
            name = data["name"]
            if name not in PINNED and name not in apps()["apps"]:
                raise ValueError
            run("osascript", "-l", "JavaScript", "-e", """
                ObjC.import('AppKit')
                function run(args) {
                    const name = args[0]
                    const list = $.NSWorkspace.sharedWorkspace.runningApplications.js
                    const match = list.find(app => app.localizedName && app.localizedName.js === name)
                    if (match) { match.activateWithOptions(2); return }
                    Application(name).activate()
                }
            """, name)
        elif path in ("/api/send", "/api/paste"):
            text = data["text"]
            if not isinstance(text, str) or not text.strip():
                raise ValueError
            name, pid = front_app()
            if name in CHAT_APPS:
                self.focus_chat(pid, name)
            run("pbcopy", input=text.encode())
            key("key code 9 using command down")
            if path == "/api/send":
                time.sleep(0.2)
                key("key code 36")
        elif path == "/api/key":
            key({"enter": "key code 36", "esc": "key code 53"}[data["key"]])
        else:
            return False
        return True


@dataclass
class TranscriptState:
    messages: deque = field(default_factory=lambda: deque(maxlen=60))
    running: bool = False
    pending: bool = False
    activity: str | None = None
    previous_source: str | None = None


class TranscriptLog:
    def __init__(self, parse):
        self.parse = parse
        self.lock = threading.Lock()
        self.path = None

    def __call__(self, path):
        with self.lock:
            stat = path.stat()
            signature = (stat.st_ino, stat.st_mtime_ns, stat.st_size)
            if path != self.path or signature != self.signature:
                self.read(path, signature)
            state = self.latest
            running = state.running or (state.pending and time.time() - stat.st_mtime < 120)
            return list(state.messages), running, state.activity if running else None

    def read(self, path, signature):
        offset = 0
        state = TranscriptState()
        if path == self.path and signature[0] == self.signature[0] and signature[2] > self.signature[2]:
            offset = self.offset
            state = replace(self.complete, messages=self.complete.messages.copy())
        latest = state
        with path.open("rb") as stream:
            stream.seek(offset)
            while offset < signature[2]:
                line = stream.readline(signature[2] - offset)
                if not line:
                    break
                if line.endswith(b"\n"):
                    offset += len(line)
                else:
                    # Show a valid final record, but re-read it when the writer appends.
                    latest = replace(state, messages=state.messages.copy())
                try:
                    item = json.loads(line)
                except (json.JSONDecodeError, UnicodeDecodeError):
                    item = None
                if item:
                    self.parse(latest, item)
                if latest is not state:
                    break
        self.path, self.signature, self.offset = path, signature, offset
        self.complete, self.latest = state, latest


TOOL_LABELS = {
    "view_file": "读取文件", "read_file": "读取文件", "view_file_outline": "读取文件",
    "write_file": "修改代码", "edit_file": "修改代码", "write_to_file": "修改代码",
    "replace_file_content": "修改代码", "multi_replace_file_content": "修改代码", "apply_patch": "修改代码",
    "run_command": "运行命令", "exec": "运行命令", "exec_command": "运行命令", "shell_command": "运行命令",
    "search_web": "搜索网页", "web_search": "搜索网页", "invoke_subagent": "启动子任务",
    "wait_agent": "等待子任务", "wait_for_subagent": "等待子任务", "wait_for_subagents": "等待子任务",
}


def tool_activity(calls):
    for name, key in (("update_focus", "focus"), ("run_command", "toolSummary")):
        for call in calls:
            if call.get("name") == name:
                text = (call.get("args") or {}).get(key)
                if text:
                    return " ".join(text.split())[:80]
    name = calls[-1].get("name")
    return TOOL_LABELS.get(name, f"调用 {name}" if name else None)


@TranscriptLog
def antigravity_messages(state, step):
    state.running = step.get("status", "DONE") != "DONE"
    kind = step.get("type")
    if kind == "USER_INPUT" and step.get("source") == "USER_EXPLICIT":
        content = step.get("content") or ""
        match = re.search(r"<USER_REQUEST>(.*?)</USER_REQUEST>", content, re.S)
        text = (match[1] if match else content).strip()
        if text:
            state.messages.append({"role": "user", "text": text})
            state.pending = True
            state.activity = None
    elif kind == "PLANNER_RESPONSE":
        text = (step.get("content") or "").strip()
        if text:
            state.messages.append({"role": "assistant", "text": text})
        calls = step.get("tool_calls")
        if text or calls:
            state.pending = bool(calls)
            state.activity = tool_activity(calls) if calls else None
    elif kind == "TOOL_OUTPUT":
        state.pending = True
        state.activity = None


def codex_rollout(title):
    if not CODEX_DB.is_file():
        return None
    with closing(sqlite3.connect(CODEX_DB.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(threads)")}
        for column in ("name", "title"):
            if column in columns:
                row = db.execute(f"SELECT rollout_path FROM threads WHERE {column} = ? "
                                 "ORDER BY updated_at DESC LIMIT 1", (title,)).fetchone()
                if row and row[0]:
                    return Path(row[0])


@TranscriptLog
def codex_messages(state, item):
    source = item.get("type")
    payload = item.get("payload", {})
    kind = payload.get("type")
    if source == "event_msg":
        if kind == "task_started":
            state.running = True
            state.previous_source = None
            state.activity = None
        elif kind in ("task_complete", "turn_aborted"):
            state.running = False
            state.activity = None
        if kind == "user_message":
            role, text = "user", payload.get("message", "")
        elif kind == "task_complete":
            role, text = "assistant", payload.get("last_agent_message") or ""
        else:
            return
    elif source == "response_item" and kind in ("function_call", "custom_tool_call"):
        state.activity = tool_activity([payload])
        return
    elif source == "response_item" and kind in ("function_call_output", "custom_tool_call_output"):
        state.activity = None
        return
    elif source == "response_item" and kind == "message":
        role = payload.get("role")
        if role not in ("user", "assistant"):
            return
        part_type = "input_text" if role == "user" else "output_text"
        text = "\n".join(part["text"] for part in payload["content"]
                         if part["type"] == part_type
                         and not (role == "user" and part["text"].lstrip().startswith(INJECTED_TEXT)))
    else:
        return
    text = text.strip()
    if not text or (role == "user" and text.startswith(INJECTED_TEXT)):
        return
    message = {"role": role, "text": text}
    paired_user = role == "user" and state.previous_source and state.previous_source != source
    if state.messages and state.messages[-1] == message and (kind == "task_complete" or paired_user):
        return
    state.messages.append(message)
    state.previous_source = source


def run(*args, input=None):
    return subprocess.run(args, input=input, capture_output=True, check=True, timeout=10).stdout


def key(command):
    run("osascript", "-e", f'tell application "System Events" to {command}')


def chat_pid(name):
    return int(run("osascript", "-l", "JavaScript", "-e", """
        ObjC.import('AppKit')
        function run(args) {
            const app = $.NSWorkspace.sharedWorkspace.runningApplications.js.find(app =>
                args[0] === 'ChatGPT' ? app.bundleIdentifier && app.bundleIdentifier.js === 'com.openai.codex'
                    : app.localizedName && app.localizedName.js === args[0])
            return app ? Number(app.processIdentifier) : 0
        }
    """, name))


def front_app():
    result = run("osascript", "-l", "JavaScript", "-e", """
        ObjC.import('AppKit')
        const app = $.NSWorkspace.sharedWorkspace.frontmostApplication
        JSON.stringify([app.localizedName.js, Number(app.processIdentifier)])
    """)
    return json.loads(result)


def apps():
    result = run("osascript", "-l", "JavaScript", "-e", """
        ObjC.import('AppKit')
        const workspace = $.NSWorkspace.sharedWorkspace
        const names = workspace.runningApplications.js
            .filter(app => Number(app.activationPolicy) === 0)
            .map(app => app.localizedName.js)
        JSON.stringify({apps: names, front: workspace.frontmostApplication.localizedName.js})
    """)
    return json.loads(result)


class RemotePad(ThreadingHTTPServer):
    def __init__(self, address, pin, mac):
        if ":" in address[0]:
            self.address_family = socket.AF_INET6
        super().__init__(address, Handler)
        self.pin = pin
        self.token = hashlib.sha256(f"mac-remote-pad:{pin}".encode()).hexdigest()
        self.mac = mac
        self.control_lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def reply(self, status, body, mime="application/json", cookie=None, conditional=False):
        if isinstance(body, dict):
            body = json.dumps(body, ensure_ascii=False).encode()
        vary = len(body) > 512 and mime.startswith(("text/", "application/json"))
        compressed = vary and any(
            re.fullmatch(r"\s*gzip\s*(?:;\s*q\s*=\s*(?!0(?:\.0*)?\s*$)[\d.]+)?\s*", part, re.I)
            for part in self.headers.get("Accept-Encoding", "").split(",")
        )
        if compressed:
            body = gzip.compress(body, compresslevel=1, mtime=0)
        if conditional:
            etag = '"' + hashlib.sha256(body).hexdigest() + '"'
            if any(tag.strip().removeprefix("W/") in (etag, "*")
                   for tag in self.headers.get("If-None-Match", "").split(",")):
                status = 304
        self.send_response(status)
        if conditional:
            self.send_header("ETag", etag)
        if vary:
            self.send_header("Vary", "Accept-Encoding")
        if status != 304:
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            if compressed:
                self.send_header("Content-Encoding", "gzip")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.send_header("Cache-Control", "no-store")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        if status != 304:
            self.wfile.write(body)

    def parse_request(self):
        if not super().parse_request():
            return False
        if not allowed_ip(self.client_address[0]):
            self.close_connection = True
            self.reply(403, {"error": "此地址无权访问。"})
            return False
        if self.path in STATIC or self.path == "/api/login":
            return True
        session = SimpleCookie(self.headers.get("Cookie", "")).get("session")
        if not session or not secrets.compare_digest(session.value.encode(), self.server.token.encode()):
            self.close_connection = True
            self.reply(401, {"error": "请先登录。"})
            return False
        return True

    def stream_transcript(self, name):
        self.close_connection = True
        current = self.server.mac.transcript(name)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        previous = None
        heartbeat = time.monotonic() + 15
        try:
            self.end_headers()
            while True:
                if current != previous:
                    data = json.dumps(current, ensure_ascii=False).encode()
                    self.wfile.write(b"data: " + data + b"\n\n")
                    previous = current
                if time.monotonic() >= heartbeat:
                    self.wfile.write(b": keepalive\n\n")
                    heartbeat = time.monotonic() + 15
                if select.select([self.connection], [], [], 0.45)[0]:
                    return
                current = self.server.mac.transcript(name)
        except (RuntimeError, OSError, subprocess.SubprocessError):
            return

    def do_GET(self):
        if self.path in STATIC:
            filename, mime = STATIC[self.path]
            if mime.startswith("text/"):
                mime += "; charset=utf-8"
            return self.reply(200, (ROOT / "static" / filename).read_bytes(), mime)
        url = urlsplit(self.path)
        try:
            if self.path == "/api/apps":
                return self.reply(200, apps())
            if self.path == "/api/antigravity/conversations":
                return self.reply(200, self.server.mac.conversations())
            if url.path in ("/api/conversations", "/api/transcript", "/api/transcript/stream"):
                name = parse_qs(url.query).get("app", [None])[0]
                if name not in CHAT_APPS:
                    return self.reply(400, {"error": "请选择 Antigravity 或 ChatGPT。"})
                if url.path == "/api/transcript":
                    return self.reply(200, self.server.mac.transcript(name), conditional=True)
                if url.path == "/api/transcript/stream":
                    return self.stream_transcript(name)
                result = self.server.mac.conversations(name)
                result["app"] = name
                result.setdefault("currentTitle", None)
                if name == "Antigravity":
                    for project in result["projects"]:
                        project["canCreate"] = project["id"] is not None
                        for item in project["conversations"]:
                            if item["id"] == result["currentId"]:
                                result["currentTitle"] = item["title"]
                return self.reply(200, result)
            if url.path == "/api/screen":
                quality = parse_qs(url.query, keep_blank_values=True).get("quality", ["clear"])
                if quality not in (["fast"], ["clear"]):
                    return self.reply(400, {"error": "画质参数有误。"})
                return self.reply(200, self.server.mac.screenshot(quality[0]), "image/jpeg", conditional=True)
        except RuntimeError as error:
            return self.reply(503, {"error": str(error)})
        except (OSError, subprocess.SubprocessError):
            message = SCREEN_ERROR if url.path == "/api/screen" else "无法获取应用列表，请先解锁 Mac。"
            return self.reply(503, {"error": message})
        self.reply(404, {"error": "路径不存在。"})

    def do_POST(self):
        try:
            if self.headers.get_content_type() != "application/json":
                raise ValueError
            length = int(self.headers["Content-Length"])
            if not 0 < length <= 1024 * 1024:
                raise ValueError
            data = json.loads(self.rfile.read(length))
            if self.path == "/api/login":
                if not secrets.compare_digest(str(data["pin"]).encode(), self.server.pin.encode()):
                    return self.reply(401, {"error": "口令错误。"})
                cookie = f"session={self.server.token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=2592000"
                return self.reply(200, {"ok": True}, cookie=cookie)
            with self.server.control_lock:
                handled = self.server.mac.control(self.path, data)
                if handled and self.path in ("/api/activate", "/api/conversations/open", "/api/antigravity/open"):
                    with self.server.mac.chat_lock:
                        self.server.mac.chat_cache.clear()
            if not handled:
                return self.reply(404, {"error": "路径不存在。"})
        except (ValueError, KeyError, TypeError):
            self.close_connection = True
            return self.reply(400, {"error": "请求参数有误。"})
        except LookupError as error:
            return self.reply(404, {"error": str(error)})
        except RuntimeError as error:
            return self.reply(503, {"error": str(error)})
        except (OSError, subprocess.SubprocessError):
            return self.reply(503, {"error": CONTROL_ERROR})
        self.reply(200, {"ok": True})


def main():
    host = os.getenv("REMOTE_PAD_HOST", "0.0.0.0")
    port = int(os.getenv("REMOTE_PAD_PORT", "8799"))
    with RemotePad((host, port), load_pin(), Mac()) as server:
        address, port = server.server_address[:2]
        addresses = [address]
        if address in ("0.0.0.0", "::"):
            addresses = ["127.0.0.1" if address == "0.0.0.0" else "::1"]
            for line in run("/sbin/ifconfig").decode().splitlines():
                fields = line.split()
                if fields and fields[0] == ("inet" if address == "0.0.0.0" else "inet6"):
                    ip = ipaddress.ip_address(fields[1].split("%")[0])
                    if any(ip in network for network in TAILSCALE):
                        addresses.append(str(ip))
        for ip in addresses:
            label = "本机" if ipaddress.ip_address(ip).is_loopback else "Tailscale"
            target = f"[{ip}]" if ":" in ip else ip
            print(f"{label}  http://{target}:{port}")
        print(f"PIN   {server.pin}")
        server.serve_forever()


if __name__ == "__main__":
    main()
