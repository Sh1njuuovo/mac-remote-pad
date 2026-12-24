import gzip
import io
import json
import operator
import os
import sqlite3
import subprocess
import tempfile
import threading
import unittest
from contextlib import nullcontext
from http.client import HTTPResponse
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import server


class ServerTests(unittest.TestCase):
    def test_allowed_ip(self):
        for address in ("127.0.0.0", "127.255.255.255", "::1", "::ffff:100.64.0.10", "100.64.0.0", "100.127.255.255",
                        "fd7a:115c:a1e0::", "fd7a:115c:a1e0:ffff:ffff:ffff:ffff:ffff"):
            self.assertTrue(server.allowed_ip(address), address)
        for address in ("126.255.255.255", "128.0.0.0", "::", "192.168.1.2", "100.63.255.255",
                        "100.128.0.0", "fd7a:115c:a1df::1", "fd7a:115c:a1e1::1"):
            self.assertFalse(server.allowed_ip(address), address)

    def test_pin_file(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(server, "ROOT", Path(directory)), \
                patch.dict(os.environ, REMOTE_PAD_PIN=""):
            pin = server.load_pin()
            self.assertRegex(pin, r"^[0-9]{6}$")
            self.assertEqual(server.load_pin(), pin)
            self.assertEqual((server.ROOT / ".pin").stat().st_mode & 0o777, 0o600)
            os.environ["REMOTE_PAD_PIN"] = "012345"
            self.assertEqual(server.load_pin(), "012345")

    def test_normalized_coordinates(self):
        self.assertEqual(server.screen_point((0.5, 0.25), 1440, 900), (720, 225))
        self.assertEqual(server.screen_point((1, 1), 1440, 900), (1439, 899))
        self.assertEqual(server.normalize(-0.1), 0)
        self.assertEqual(server.normalize(1.1), 1)
        with self.assertRaises(ValueError):
            server.normalize(float("nan"))


@patch.object(server.Handler, "log_message")
class RouteTests(unittest.TestCase):
    def setUp(self):
        self.mac = server.Mac.__new__(server.Mac)
        self.mac.chat_cache = {}
        self.mac.chat_lock = threading.RLock()
        self.mac.check_unlocked = Mock()
        self.mac.position = (0.5, 0.5)
        self.mac.cg = Mock()
        self.mac.cf = Mock()
        self.mac.cg.CGDisplayBounds.return_value = server.Rect(server.Point(), 1440, 900)
        self.host = SimpleNamespace(pin="012345", token="test-token", mac=self.mac,
                                    control_lock=threading.Lock())

    def request(self, path, data=None, cookie="session=test-token", ip="127.0.0.1", headers=None):
        method = "GET" if data is None else "POST"
        body = b"" if data is None else json.dumps(data).encode()
        extra = "".join(f"{key}: {value}\r\n" for key, value in (headers or {}).items())
        headers = (f"{method} {path} HTTP/1.1\r\nCookie: {cookie}\r\n{extra}"
                   f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n")
        connection = Mock()
        connection.makefile.return_value = io.BytesIO(headers.encode() + body)
        output = io.BytesIO()
        connection.sendall.side_effect = output.write
        server.Handler(connection, (ip, 1234), self.host)
        output.seek(0)
        connection.makefile.return_value = output
        response = HTTPResponse(connection)
        self.addCleanup(response.close)
        response.begin()
        return response

    def test_keep_alive(self, log):
        connection = Mock()
        request = b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n"
        connection.makefile.return_value = io.BytesIO(request * 2)
        output = io.BytesIO()
        connection.sendall.side_effect = output.write
        server.Handler(connection, ("127.0.0.1", 1234), self.host)
        wire = output.getvalue()
        content = (server.ROOT / "static/index.html").read_bytes()
        for _ in range(2):
            headers, body = wire.split(b"\r\n\r\n", 1)
            self.assertTrue(headers.startswith(b"HTTP/1.1 200 OK\r\n"))
            self.assertNotIn(b"Connection: close", headers)
            self.assertIn(f"Content-Length: {len(content)}".encode(), headers.split(b"\r\n"))
            self.assertEqual(body[:len(content)], content)
            wire = body[len(content):]
        self.assertEqual(wire, b"")

    def test_gzip_and_transcript_etag(self, log):
        headers = {"Accept-Encoding": "br, gzip"}
        response = self.request("/app.js", headers=headers)
        self.assertEqual(response.getheader("Content-Encoding"), "gzip")
        self.assertEqual(response.getheader("Vary"), "Accept-Encoding")
        content = response.read()
        self.assertEqual(len(content), int(response.getheader("Content-Length")))
        self.assertEqual(gzip.decompress(content), self.request("/app.js").read())
        url = "/api/transcript?app=ChatGPT"
        result = {"messages": [{"role": "user", "text": "x" * 600}]}
        self.mac.transcript = Mock(return_value=result)
        response = self.request(url, headers=headers)
        self.assertEqual(json.loads(gzip.decompress(response.read())), result)
        tag = response.getheader("ETag")
        self.assertRegex(tag, '^"[^"]+"$')
        headers["If-None-Match"] = tag
        cached = self.request(url, headers=headers)
        self.assertEqual((cached.status, cached.read()), (304, b""))
        self.assertEqual(cached.getheader("ETag"), tag)
        self.assertNotEqual(self.request(url).getheader("ETag"), tag)
        result["messages"].clear()
        changed = self.request(url, headers=headers)
        self.assertEqual(changed.status, 200)
        self.assertIsNone(changed.getheader("Content-Encoding"))

    def test_stream_access(self, log):
        url = "/api/transcript/stream?app=Antigravity"
        self.assertEqual(self.request(url, cookie="").status, 401)
        self.assertEqual(self.request(url, ip="192.0.2.1").status, 403)
        self.assertEqual(self.request("/api/transcript/stream?app=unknown").status, 400)
        self.mac.check_unlocked.side_effect = RuntimeError("locked")
        self.assertEqual(self.request(url).status, 503)

    @patch("server.select.select")
    def test_stream_updates_and_disconnect(self, wait, log):
        first = {"running": True, "activity": "运行命令"}
        last = {"running": False, "activity": None}
        self.mac.transcript = Mock(side_effect=[first, dict(first), last])
        wait.side_effect = [([], [], []), ([], [], []), ([True], [], [])]
        with patch("server.time.monotonic", side_effect=[0, 0, 15, 15, 16]):
            response = self.request("/api/transcript/stream?app=ChatGPT")
        self.assertEqual(response.getheader("Content-Type"), "text/event-stream")
        self.assertTrue(response.will_close)
        self.assertEqual(response.read().decode().split("\n\n"), [
            "data: " + json.dumps(first, ensure_ascii=False), ": keepalive",
            "data: " + json.dumps(last), ""])
        self.assertEqual(wait.call_args.args[-1], 0.45)
        self.assertEqual(self.mac.transcript.call_args_list, [call("ChatGPT")] * 3)

    @patch("server.select.select", return_value=([], [], []))
    def test_stream_stops_on_lock(self, wait, log):
        self.mac.transcript = Mock(side_effect=[{"running": False}, RuntimeError("locked")])
        response = self.request("/api/transcript/stream?app=Antigravity")
        self.assertEqual(response.read(), b'data: {"running": false}\n\n')

    def test_public_icons(self, log):
        svg = self.request("/icon.svg", cookie="")
        self.assertEqual(svg.status, 200)
        self.assertEqual(svg.getheader("Content-Type"), "image/svg+xml")
        self.assertIn(b"<svg", svg.read())

        png = self.request("/icon.png", cookie="")
        self.assertEqual(png.status, 200)
        self.assertEqual(png.getheader("Content-Type"), "image/png")
        self.assertEqual(png.read(8), b"\x89PNG\r\n\x1a\n")

    def test_public_manifest(self, log):
        response = self.request("/manifest.json", cookie="")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader("Content-Type"), "application/manifest+json")
        manifest = json.loads(response.read())
        self.assertEqual(manifest["name"], "Mac Remote Pad")
        self.assertEqual(manifest["short_name"], "Mac Pad")
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual(manifest["background_color"], "#101113")
        self.assertEqual(manifest["theme_color"], "#101113")
        self.assertEqual({icon["src"] for icon in manifest["icons"]}, {"/icon.png", "/icon.svg"})

    def test_pwa_ip_restriction(self, log):
        for path in ("/icon.svg", "/icon.png", "/manifest.json"):
            with self.subTest(path=path):
                self.assertEqual(self.request(path, cookie="", ip="192.168.1.1").status, 403)

    def test_access_and_login(self, log):
        self.assertEqual(self.request("/", ip="192.168.1.1").status, 403)
        self.assertEqual(self.request("/api/login", {"pin": "012345"}, ip="10.0.0.1").status, 403)
        self.assertEqual(self.request("/", cookie="").status, 200)
        self.assertEqual(self.request("/api/screen", cookie="").status, 401)
        self.assertEqual(self.request("/api/send", {"text": "x"}, cookie="session=bad").status, 401)
        self.assertEqual(self.request("/api/login", {"pin": "123456"}, cookie="").status, 401)
        response = self.request("/api/login", {"pin": "012345"}, cookie="", ip="100.64.1.1")
        self.assertEqual(response.status, 200)
        self.assertIn("HttpOnly", response.getheader("Set-Cookie"))
        cookie = response.getheader("Set-Cookie").split(";")[0]
        self.assertEqual(self.request("/api/key", {"key": "unknown"}, cookie).status, 400)
        self.assertEqual(self.request("/api/unknown", {}).status, 404)

    @patch("server.run")
    def test_apps_and_activation(self, run, log):
        apps = {"apps": ["Finder", "ChatGPT"], "front": "Finder"}
        run.return_value = json.dumps(apps).encode()
        self.assertEqual(json.loads(self.request("/api/apps").read()), apps)
        self.assertEqual(self.request("/api/activate", {"name": "Finder"}).status, 200)
        self.assertEqual(run.call_args.args[-1], "Finder")
        self.assertEqual(self.request("/api/activate", {"name": "Google Chrome"}).status, 200)
        self.assertEqual(self.request("/api/activate", {"name": "unknown"}).status, 400)

    @patch("server.run")
    def test_screenshot(self, run, log):
        def capture(command, *args):
            Path(args[-1]).write_bytes(b"raw" if command == "screencapture" else b"small")

        run.side_effect = capture
        with patch.dict(os.environ, {}, clear=True):
            response = self.request("/api/screen")
        self.assertEqual(response.getheader("Content-Type"), "image/jpeg")
        self.assertEqual(response.read(), b"small")
        raw, compressed = [item.args for item in run.call_args_list]
        self.assertEqual(raw[:-1], ("screencapture", "-x", "-t", "jpg", "-C", "-D", "1"))
        self.assertEqual(compressed[:-1], ("sips", "-Z", "1440", "-s", "formatOptions", "60", raw[-1], "--out"))
        with patch.dict(os.environ, REMOTE_PAD_MAX_PX="960", REMOTE_PAD_JPEG_QUALITY="45"):
            self.mac.screenshot()
        self.assertEqual(run.call_args.args[1:6], ("-Z", "960", "-s", "formatOptions", "45"))
        run.side_effect = subprocess.CalledProcessError(1, "screencapture")
        response = self.request("/api/screen")
        self.assertEqual(response.status, 503)
        self.assertIn("屏幕录制", json.loads(response.read())["error"])

    @patch("server.run")
    def test_screen_quality_and_etag(self, run, log):
        def capture(command, *args):
            if command == "sips":
                Path(args[-1]).write_bytes(args[1].encode() * 300)

        run.side_effect = capture
        with patch.dict(os.environ, REMOTE_PAD_MAX_PX="1200", REMOTE_PAD_JPEG_QUALITY="55"):
            url = "/api/screen?quality=fast"
            response = self.request(url, headers={"Accept-Encoding": "gzip"})
            self.assertEqual(run.call_args.args[1:6], ("-Z", "960", "-s", "formatOptions", "45"))
            self.assertIsNone(response.getheader("Content-Encoding"))
            tag = response.getheader("ETag")
            self.assertRegex(tag, '^"[^"]+"$')
            headers = {"If-None-Match": tag}
            cached = self.request(url, headers=headers)
            self.assertEqual((cached.status, cached.read()), (304, b""))
            clear = self.request("/api/screen?quality=clear", headers=headers)
            self.assertEqual(run.call_args.args[1:6], ("-Z", "1200", "-s", "formatOptions", "55"))
            self.assertEqual(clear.status, 200)
            self.assertNotEqual(clear.getheader("ETag"), tag)
        self.assertEqual(self.request("/api/screen?quality=bad").status, 400)
        self.assertEqual(self.request("/api/screen?quality=").status, 400)

    @patch("server.run")
    def test_screenshot_fallback(self, run, log):
        def capture(command, *args):
            if command == "sips":
                raise failure
            Path(args[-1]).write_bytes(b"original")

        run.side_effect = capture
        for failure in (FileNotFoundError(), subprocess.CalledProcessError(1, "sips")):
            self.assertEqual(self.request("/api/screen").read(), b"original")

    def test_click_and_scroll(self, log):
        cg = self.mac.cg
        self.assertEqual(self.request("/api/scroll", {"direction": "up"}).status, 200)
        center = cg.CGEventSetLocation.call_args.args[1]
        self.assertEqual((center.x, center.y), (720, 450))
        cg.CGEventCreateScrollWheelEvent2.assert_called_once_with(None, 1, 1, 6, 0, 0)
        self.assertEqual(self.request("/api/click", {"x": -1, "y": 2}).status, 200)
        events = cg.CGEventCreateMouseEvent.call_args_list[-3:]
        self.assertEqual([event.args[1] for event in events], [5, 1, 2])
        point = events[0].args[2]
        self.assertEqual((point.x, point.y), (0, 899))
        self.assertEqual(self.request("/api/scroll", {"direction": "down"}).status, 200)
        target = cg.CGEventSetLocation.call_args.args[1]
        self.assertEqual((target.x, target.y), (0, 899))
        cg.CGEventCreateScrollWheelEvent2.assert_called_with(None, 1, 1, -6, 0, 0)
        cg.CGPreflightPostEventAccess.return_value = False
        response = self.request("/api/click", {"x": 0, "y": 0})
        self.assertEqual(response.status, 503)
        self.assertIn("辅助功能", json.loads(response.read())["error"])

    def setup_chat(self, tree):
        self.mac.ax = Mock()
        self.mac.ax.AXUIElementCreateApplication.return_value = "app"
        self.mac.cf_true = 123
        self.mac.cf_string = nullcontext
        self.mac.attribute = lambda element, name: nullcontext(tree[element].get(name))
        self.mac.ax_text = lambda element, name: tree[element].get(name, "")
        self.mac.ax_rect = lambda element: tree[element].get("rect")
        self.mac.cf.CFEqual.side_effect = operator.eq
        self.mac.cf.CFArrayGetCount.side_effect = len
        self.mac.cf.CFArrayGetValueAtIndex.side_effect = operator.getitem
        self.mac.cf.CFBooleanGetValue.side_effect = bool
        self.mac.cf.CFRetain.side_effect = lambda element: element
        self.mac.ax.AXUIElementPerformAction.return_value = 0

    def setup_sidebar(self):
        self.enterContext(patch("server.chat_pid", return_value=42))
        tree = {
            "app": {"AXMainWindow": "window"},
            "window": {"AXChildren": ["internal", "page"]},
            "internal": {"AXRole": "AXWebArea", "AXURL": "file:///c/internal"},
            "page": {"AXRole": "AXWebArea", "AXURL": "https://ag/c/chat?project=p1",
                     "AXChildren": ["home", "general", "loose", "sidebar", "body"]},
            "home": {"AXRole": "AXLink", "AXURL": "https://ag/", "AXTitle": "Home"},
            "general": {"AXRole": "AXLink", "AXURL": "https://ag/", "AXTitle": "New Conversation"},
            "loose": {"AXRole": "AXLink", "AXURL": "https://ag/c/other", "AXTitle": "未分组"},
            "sidebar": {"AXChildren": ["title", "more", "new", "chat", "duplicate", "projects", "new2"]},
            "title": {"AXRole": "AXButton", "AXTitle": "DemoProject"},
            "more": {"AXRole": "AXButton", "AXTitle": "Show 3 More"},
            "new": {"AXRole": "AXLink", "AXDescription": "New Conversation in Project",
                    "AXURL": "https://ag/?project=p1"},
            "chat": {"AXRole": "AXLink", "AXURL": "https://ag/c/chat", "AXDescription": "手机遥控"},
            "duplicate": {"AXRole": "AXLink", "AXURL": "https://ag/c/chat", "AXTitle": "重复"},
            "projects": {"AXRole": "AXButton", "AXTitle": "Projects"},
            "new2": {"AXRole": "AXLink", "AXDescription": "New Conversation in Project",
                     "AXURL": "https://ag/?project=p2"},
            "body": {"AXRole": "AXLink", "AXURL": "https://ag/c/body", "AXTitle": "正文链接", "x": 350},
        }
        self.setup_chat(tree)
        self.mac.ax_position = lambda element: server.Point(tree[element].get("x", 20), 100)
        return tree

    @patch("server.run")
    @patch("server.time.monotonic", return_value=0)
    def test_chat_cache(self, now, run, log):
        self.setup_sidebar()
        self.mac.read_sidebar = Mock(wraps=self.mac.read_sidebar)
        for _ in range(2):
            self.mac.conversations(current_only=True)
        self.assertEqual(self.mac.read_sidebar.call_count, 1)
        self.mac.conversations()
        self.assertEqual(server.chat_pid.call_count, 1)
        now.return_value = 1.6
        self.mac.conversations(current_only=True)
        self.assertEqual(self.mac.read_sidebar.call_count, 3)
        self.assertEqual(server.chat_pid.call_count, 2)
        for path, data in [
            ("/api/activate", {"name": "Antigravity"}),
            ("/api/conversations/open", {"app": "Antigravity", "type": "conversation", "id": "chat"}),
        ]:
            self.assertEqual(self.request(path, data).status, 200)
            calls = self.mac.read_sidebar.call_count
            self.mac.conversations(current_only=True)
            self.assertEqual(self.mac.read_sidebar.call_count, calls + 1)
        self.assertEqual(server.chat_pid.call_count, 4)

    def test_incremental_transcript(self, log):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "log.jsonl"
        first = json.dumps({"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "Hi"})
        second = json.dumps({"type": "PLANNER_RESPONSE", "content": "Answer"})
        path.write_text(first + "\n")
        with patch("server.json.loads", wraps=json.loads) as parse:
            original = server.antigravity_messages(path)
            self.assertEqual(original, server.antigravity_messages(path))
            self.assertEqual(parse.call_count, 1)
            with path.open("a") as stream:
                stream.write(second + "\n")
            messages, running, _ = server.antigravity_messages(path)
            self.assertEqual(parse.call_count, 2)
            self.assertEqual([m["text"] for m in messages], ["Hi", "Answer"])
            self.assertFalse(running)
        with path.open("a") as stream:
            stream.write(first[:12])
        self.assertEqual(server.antigravity_messages(path)[0], messages)
        with path.open("a") as stream:
            stream.write(first[12:] + "\n")
        self.assertEqual(len(server.antigravity_messages(path)[0]), 3)
        path.write_text(second + "\n")
        self.assertEqual(server.antigravity_messages(path)[0], [{"role": "assistant", "text": "Answer"}])
        replacement = path.with_name("new.jsonl")
        replacement.write_text(first + "\n")
        replacement.replace(path)
        self.assertEqual(server.antigravity_messages(path), original)

    def test_antigravity_activity(self, log):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(server, "AG_BRAIN", root))
        self.mac.conversations = Mock(return_value={"currentId": "chat"})
        path = root / "chat/.system_generated/logs/transcript.jsonl"
        path.parent.mkdir(parents=True)
        command = {"name": "run_command", "args": {"toolSummary": "运行测试"}}
        focus = {"name": "update_focus", "args": {"focus": "检查结果"}}
        for calls, expected in [([command, focus], "检查结果"), ([command], "运行测试"),
                                ([{"name": "view_file"}], "读取文件"), ([{"name": "search_web"}], "搜索网页")]:
            with path.open("a") as stream:
                stream.write(json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": calls}) + "\n")
            result = json.loads(self.request("/api/transcript?app=Antigravity").read())
            self.assertEqual(result["activity"], expected)
        with patch("server.time.time", return_value=path.stat().st_mtime + 121):
            self.assertEqual(server.antigravity_messages(path)[1:], (False, None))

    def test_codex_activity(self, log):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "session.jsonl"
        path.write_text('{"type":"event_msg","payload":{"type":"task_started"}}\n')
        for kind, name, expected in [
            ("function_call", "exec_command", "运行命令"), ("function_call_output", "", None),
            ("custom_tool_call", "apply_patch", "修改代码"), ("function_call", "lookup", "调用 lookup"),
        ]:
            with path.open("a") as stream:
                stream.write(json.dumps({"type": "response_item", "payload": {"type": kind, "name": name}}) + "\n")
            self.assertEqual(server.codex_messages(path)[1:], (True, expected))
        with path.open("a") as stream:
            stream.write('{"type":"event_msg","payload":{"type":"task_complete"}}\n')
        self.assertEqual(server.codex_messages(path)[1:], (False, None))

    def test_antigravity_transcript(self, log):
        tree = self.setup_sidebar()
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(server, "AG_BRAIN", root))
        url = "/api/transcript?app=Antigravity"
        self.assertEqual(self.request(url, cookie="").status, 401)
        self.assertEqual(self.request("/api/transcript?app=Finder").status, 400)
        self.assertEqual(json.loads(self.request(url).read()), {
            "app": "Antigravity", "title": "手机遥控", "running": False, "messages": [], "sourceFound": False,
            "activity": None,
        })
        logs = root / "chat/.system_generated/logs"
        logs.mkdir(parents=True)
        user = {"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "  Hello  ", "status": "DONE"}
        (logs / "transcript.jsonl").write_text(json.dumps(user))
        result = json.loads(self.request(url).read())
        self.assertEqual(result["messages"], [{"role": "user", "text": "Hello"}])
        self.assertTrue(result["running"])
        path = logs / "transcript_full.jsonl"
        steps = [dict(user, source="SYSTEM"), dict(user, content="meta<USER_REQUEST>\n Ask \n</USER_REQUEST>"),
                 {"type": "PLANNER_RESPONSE", "content": "  "},
                 {"type": "PLANNER_RESPONSE", "content": " Answer ", "status": "DONE"}]
        path.write_text("\n".join(map(json.dumps, steps)))
        self.assertEqual(json.loads(self.request(url).read()), {
            "app": "Antigravity", "title": "手机遥控", "running": False, "sourceFound": True,
            "activity": None,
            "messages": [{"role": "user", "text": "Ask"}, {"role": "assistant", "text": "Answer"}],
        })
        for step in (dict(steps[-1], status="IN_PROGRESS"), dict(steps[-1], tool_calls=[{}]),
                     {"type": "TOOL_OUTPUT", "status": "DONE"}):
            path.write_text(json.dumps(step))
            self.assertTrue(server.antigravity_messages(path)[1])
        os.utime(path, (1, 1))
        self.assertFalse(server.antigravity_messages(path)[1])
        path.write_text("\n".join(json.dumps(dict(user, content=str(i))) for i in range(65)))
        result = json.loads(self.request(url).read())
        self.assertEqual([item["text"] for item in result["messages"]], [str(i) for i in range(5, 65)])
        tree["page"]["AXURL"] = "https://ag/"
        with patch("server.time.monotonic", return_value=server.time.monotonic() + 2):
            self.assertFalse(json.loads(self.request(url).read())["sourceFound"])

    def test_conversations(self, log):
        tree = self.setup_sidebar()
        response = self.request("/api/antigravity/conversations")
        self.assertEqual(response.status, 200)
        self.assertEqual(json.loads(response.read()), {
            "currentId": "chat", "currentProjectId": "p1", "canCreateGeneral": True,
            "projects": [
                {"id": None, "name": "默认", "conversations": [{"id": "other", "title": "未分组"}]},
                {"id": "p1", "name": "DemoProject", "conversations": [{"id": "chat", "title": "手机遥控"}]},
                {"id": "p2", "name": "p2", "conversations": []},
            ],
        })
        result = json.loads(self.request("/api/conversations?app=Antigravity").read())
        self.assertEqual(result["currentTitle"], "手机遥控")
        self.assertEqual([group["canCreate"] for group in result["projects"]], [False, True, True])
        tree["page"]["AXURL"] = "https://ag/?project=p2"
        result = json.loads(self.request("/api/antigravity/conversations").read())
        self.assertIsNone(result["currentId"])
        self.assertEqual(result["currentProjectId"], "p2")

    @patch("server.time.sleep")
    def test_conversations_retry(self, sleep, log):
        tree = self.setup_sidebar()
        window = tree["app"].pop("AXMainWindow")
        sleep.side_effect = lambda delay: tree["app"].update(AXFocusedWindow=window)
        result = json.loads(self.request("/api/antigravity/conversations").read())
        sleep.assert_called_once_with(0.15)
        self.assertEqual(result["currentId"], "chat")

    @patch("server.chat_pid", return_value=0)
    def test_conversations_not_running(self, pid, log):
        response = self.request("/api/antigravity/conversations")
        self.assertEqual(json.loads(response.read()), {
            "currentId": None, "currentProjectId": None, "canCreateGeneral": False, "projects": [],
        })

    def test_open_conversation_and_new_chats(self, log):
        self.setup_sidebar()
        press = self.mac.ax.AXUIElementPerformAction
        for payload, element in [
            ({"type": "conversation", "id": "chat"}, "chat"),
            ({"type": "new", "projectId": "p1"}, "new"),
            ({"type": "new", "projectId": None}, "general"),
        ]:
            with self.subTest(element=element):
                response = self.request("/api/antigravity/open", payload)
                self.assertEqual(response.status, 200)
                press.assert_called_once_with(element, "AXPress")
                press.reset_mock()
        response = self.request("/api/antigravity/open", {"type": "conversation", "id": "body"})
        self.assertEqual(response.status, 404)
        self.assertIn("未找到", json.loads(response.read())["error"])
        self.assertEqual(self.request("/api/antigravity/open", {"type": "new"}).status, 400)
        press.assert_not_called()

    @patch("server.time.sleep")
    @patch("server.run", return_value=b'["Antigravity", 42]')
    def test_focus_message_input_before_send(self, run, sleep, log):
        self.setup_chat({
            "app": {"AXFocusedWindow": "window"},
            "window": {"AXChildren": ["lower", "chat"]},
            "lower": {"AXRole": "AXTextArea", "rect": server.Rect(server.Point(10, 800), 300, 60)},
            "chat": {"AXRole": "AXTextArea", "AXDescription": "Message input",
                     "rect": server.Rect(server.Point(200, 600), 500, 80)},
        })
        self.mac.position = (0.1, 0.3)
        actions = Mock()
        actions.attach_mock(self.mac.cg.CGEventCreateMouseEvent, "mouse")
        actions.attach_mock(sleep, "sleep")
        actions.attach_mock(run, "run")
        self.assertEqual(self.request("/api/send", {"text": "hi"}).status, 200)
        self.mac.ax.AXUIElementCreateApplication.assert_called_once_with(42)
        self.mac.ax.AXUIElementSetAttributeValue.assert_called_once_with("app", "AXManualAccessibility", 123)
        events = self.mac.cg.CGEventCreateMouseEvent.call_args_list
        self.assertEqual([event.args[1] for event in events], [5, 1, 2])
        point = events[0].args[2]
        self.assertEqual((point.x, point.y), (450, 640))
        self.assertEqual(self.mac.position, (0.1, 0.3))
        self.assertEqual(actions.mock_calls[3:6], [
            call.mouse(None, 2, point, 0), call.sleep(0.08), call.run("pbcopy", input=b"hi")
        ])
        self.mac.cf.CFRelease.assert_any_call("app")

    @patch("server.time.sleep")
    @patch("server.run", return_value=b'["Antigravity", 42]')
    def test_focus_already_in_text_area(self, run, sleep, log):
        self.setup_chat({"app": {"AXFocusedUIElement": "chat"}, "chat": {"AXRole": "AXTextArea"}})
        self.assertEqual(self.request("/api/paste", {"text": "hi"}).status, 200)
        self.mac.cg.CGEventCreateMouseEvent.assert_not_called()
        sleep.assert_not_called()
        run.assert_any_call("pbcopy", input=b"hi")

    @patch("server.time.sleep")
    @patch("server.run", return_value=b'["Antigravity", 42]')
    def test_missing_input_retries_then_pastes(self, run, sleep, log):
        self.setup_chat({"app": {}})
        self.mac.input_center = Mock(return_value=None)
        self.assertEqual(self.request("/api/paste", {"text": "hi"}).status, 200)
        self.assertEqual(self.mac.input_center.call_count, 2)
        sleep.assert_called_once_with(0.15)
        self.mac.cg.CGEventCreateMouseEvent.assert_not_called()
        run.assert_any_call("pbcopy", input=b"hi")
        self.assertIn("key code 9 using command down", run.call_args.args[-1])

    @patch("server.time.sleep")
    @patch("server.run", return_value=b'["Antigravity", 42]')
    def test_retry_finds_lowest_visible_text_area(self, run, sleep, log):
        tree = {
            "app": {},
            "main": {"AXChildren": ["top", "lower", "hidden", "small"]},
            "top": {"AXRole": "AXTextArea", "rect": server.Rect(server.Point(40, 30), 400, 30)},
            "lower": {"AXRole": "AXTextArea", "rect": server.Rect(server.Point(40, 500), 400, 60)},
            "hidden": {"AXRole": "AXTextArea", "AXHidden": True, "rect": server.Rect(server.Point(40, 600), 400, 60)},
            "small": {"AXRole": "AXTextArea", "rect": server.Rect(server.Point(40, 700), 50, 10)},
        }
        self.setup_chat(tree)
        sleep.side_effect = lambda delay: tree["app"].update(AXMainWindow="main")
        self.assertEqual(self.request("/api/paste", {"text": "hi"}).status, 200)
        self.assertEqual(sleep.call_args_list, [call(0.15), call(0.08)])
        point = self.mac.cg.CGEventCreateMouseEvent.call_args.args[2]
        self.assertEqual((point.x, point.y), (240, 530))

    @patch("server.run", return_value=b'["ChatGPT", 42]')
    @patch("server.time.sleep")
    def test_codex_focus(self, sleep, run, log):
        tree = {
            "app": {"AXWindows": ["window"]},
            "window": {"AXChildren": ["search", "chat"]},
            "search": {"AXRole": "AXTextArea", "rect": server.Rect(server.Point(10, 800), 200, 40)},
            "chat": {"AXRole": "AXTextArea", "rect": server.Rect(server.Point(300, 600), 713, 40)},
        }
        self.setup_chat(tree)
        self.mac.position = (0.25, 0.75)
        for path, key in [("send", "AXPlaceholderValue"), ("paste", "AXDescription")]:
            tree["chat"][key] = "和 Codex 一起工作…"
            self.assertEqual(self.request("/api/" + path, {"text": "hi"}).status, 200)
            point = self.mac.cg.CGEventCreateMouseEvent.call_args.args[2]
            self.assertEqual((point.x, point.y), (656.5, 620))
            self.assertEqual(self.mac.position, (0.25, 0.75))
            del tree["chat"][key]
        self.assertEqual(self.mac.cg.CGEventCreateMouseEvent.call_count, 6)
        self.assertEqual(sleep.call_args_list, [call(0.08), call(0.2), call(0.08)])
        self.assertEqual(run.call_args_list.count(call("pbcopy", input=b"hi")), 2)
        self.assertEqual(self.request("/api/paste", {"text": "hi"}).status, 200)
        point = self.mac.cg.CGEventCreateMouseEvent.call_args.args[2]
        self.assertEqual((point.x, point.y), (110, 820))

    def setup_codex(self):
        self.enterContext(patch("server.chat_pid", return_value=42))
        tree = {
            "app": {"AXWindows": ["window"]},
            "window": {"AXTitle": "手机遥控", "AXChildren": ["page"]},
            "page": {"AXRole": "AXWebArea", "AXChildren": []},
        }

        def button(key, title, x=12, width=250, height=32, description=""):
            tree["page"]["AXChildren"].append(key)
            tree[key] = {"AXRole": "AXButton", "AXTitle": title, "AXDescription": description,
                         "rect": server.Rect(server.Point(x, 100), width, height)}

        button("general", "新聊天")
        button("pinned", "置顶")
        button("pin", "同名聊天")
        button("projects", "Projects")
        button("add", "添加新项目")
        button("vibe", "DemoProject")
        button("new", "", 225, 20, description="在 DemoProject 中开始新聊天")
        button("chat", "手机遥控", height=0)
        button("pinChat", "置顶聊天", 140, 20)
        button("archive", "归档聊天", 200, 20)
        button("more", "展开显示")
        button("tool", "悬浮图标", 20, 24)
        button("body", "正文", 350)
        button("finance", "Finance")
        button("newFinance", "Start new chat in Finance", 220, 20)
        button("budget", "预算")
        button("recent", "Recent")
        button("same", "同名聊天")
        button("plugins", "插件")
        self.setup_chat(tree)
        return tree

    def test_codex_transcript(self, log):
        tree = self.setup_codex()
        tree["window"]["AXTitle"] = "Example"
        url = "/api/transcript?app=ChatGPT"
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        database = root / "state.sqlite"
        rollout = root / "session.jsonl"
        self.enterContext(patch.object(server, "CODEX_DB", database))
        self.assertFalse(json.loads(self.request(url).read())["sourceFound"])
        db = sqlite3.connect(database)
        self.addCleanup(db.close)
        with db:
            db.execute("CREATE TABLE threads (name TEXT, title TEXT, updated_at INTEGER, rollout_path TEXT)")
            db.executemany("INSERT INTO threads VALUES (?, ?, ?, ?)", [
                ("Example", "Original", 1, str(root / "old.jsonl")),
                ("Example", "Original", 2, str(rollout)),
                (None, "Example", 3, str(root / "other.jsonl")),
            ])
        self.assertEqual(server.codex_rollout("Original"), rollout)
        self.assertFalse(json.loads(self.request(url).read())["sourceFound"])

        def event(kind, **fields):
            return {"type": "event_msg", "payload": {"type": kind, **fields}}

        def message(role, *parts):
            kind = "input_text" if role == "user" else "output_text"
            content = [{"type": kind, "text": text} for text in parts]
            return {"type": "response_item", "payload": {"type": "message", "role": role, "content": content}}

        items = [event("task_started"), message("user", "# AGENTS.md instructions\nrules", "<environment_context>",
                 "<permissions instructions>", "<INSTRUCTIONS>", "<app-context>", "<turn_aborted>", "<skill>", "Hi"),
                 event("user_message", message="Hi"), message("assistant", "First", "Second")]
        rollout.write_text("\n".join(map(json.dumps, items)))
        expected = [{"role": "user", "text": "Hi"}, {"role": "assistant", "text": "First\nSecond"}]
        self.assertEqual(json.loads(self.request(url).read()), {
            "app": "ChatGPT", "title": "Example", "running": True, "sourceFound": True, "messages": expected,
            "activity": None,
        })
        items.extend([event("task_complete", last_agent_message="First\nSecond"), event("task_started"),
                      event("user_message", message="Continue"), event("task_complete", last_agent_message="Done")])
        rollout.write_text("\n".join(map(json.dumps, items)))
        result = json.loads(self.request(url).read())
        self.assertFalse(result["running"])
        self.assertEqual(result["messages"], expected + [
            {"role": "user", "text": "Continue"}, {"role": "assistant", "text": "Done"}])
        rollout.write_text("\n".join(map(json.dumps, [event("task_started"), event("turn_aborted")])))
        self.assertFalse(json.loads(self.request(url).read())["running"])
        tree["window"]["AXTitle"] = "New chat"
        self.enterContext(patch("server.time.monotonic", return_value=server.time.monotonic() + 2))
        self.assertEqual(json.loads(self.request(url).read()), {
            "app": "ChatGPT", "title": None, "running": False, "messages": [], "sourceFound": False,
            "activity": None,
        })

    def test_codex_conversations(self, log):
        tree = self.setup_codex()
        result = json.loads(self.request("/api/conversations?app=ChatGPT").read())
        groups = result["projects"]
        self.assertEqual(result["app"], "ChatGPT")
        self.assertTrue(result["canCreateGeneral"])
        self.assertEqual([group["name"] for group in groups], ["置顶", "DemoProject", "Finance", "最近"])
        self.assertEqual([group["canCreate"] for group in groups], [False, True, True, False])
        self.assertEqual([[item["title"] for item in group["conversations"]] for group in groups],
                         [["同名聊天"], ["手机遥控"], ["预算"], ["同名聊天"]])
        self.assertEqual(result["currentTitle"], "手机遥控")
        self.assertEqual(result["currentId"], groups[1]["conversations"][0]["id"])
        self.assertEqual(result["currentProjectId"], groups[1]["id"])
        tree["window"]["AXTitle"] = "新聊天"
        result = json.loads(self.request("/api/conversations?app=ChatGPT").read())
        self.assertIsNone(result["currentTitle"])
        self.assertIsNone(result["currentId"])

    def test_codex_open(self, log):
        self.setup_codex()
        groups = json.loads(self.request("/api/conversations?app=ChatGPT").read())["projects"]
        press = self.mac.ax.AXUIElementPerformAction
        for payload, element in [
            ({"type": "conversation", "id": groups[1]["conversations"][0]["id"]}, "chat"),
            ({"type": "conversation", "id": groups[3]["conversations"][0]["id"]}, "same"),
            ({"type": "new", "projectId": groups[1]["id"]}, "new"),
            ({"type": "new", "projectId": groups[2]["id"]}, "newFinance"),
            ({"type": "new", "projectId": None}, "general"),
        ]:
            with self.subTest(element=element):
                response = self.request("/api/conversations/open", {"app": "ChatGPT", **payload})
                self.assertEqual(response.status, 200)
                press.assert_called_once_with(element, "AXPress")
                press.reset_mock()
        self.assertEqual(self.request("/api/conversations?app=Chrome").status, 400)
        self.assertEqual(self.request("/api/conversations/open", {"app": "ChatGPT", "type": "new",
                                                                  "projectId": groups[0]["id"]}).status, 404)
        press.assert_not_called()

    @patch("server.front_app", return_value=("Google Chrome", 42))
    @patch("server.time.sleep")
    @patch("server.run")
    def test_send_paste_and_keys(self, run, sleep, front_app, log):
        self.mac.focus_chat = Mock()
        text = "第一行\n第二行"
        paste = [call("pbcopy", input=text.encode()),
                 call("osascript", "-e", 'tell application "System Events" to key code 9 using command down')]
        enter = call("osascript", "-e", 'tell application "System Events" to key code 36')
        esc = call("osascript", "-e", 'tell application "System Events" to key code 53')
        self.assertEqual(self.request("/api/send", {"text": text}).status, 200)
        self.assertEqual(run.call_args_list, paste + [enter])
        sleep.assert_called_once_with(0.2)
        run.reset_mock()
        self.assertEqual(self.request("/api/paste", {"text": text}).status, 200)
        self.assertEqual(run.call_args_list, paste)
        self.assertEqual(front_app.call_count, 2)
        self.mac.focus_chat.assert_not_called()
        self.assertEqual(self.request("/api/key", {"key": "enter"}).status, 200)
        self.assertEqual(self.request("/api/key", {"key": "esc"}).status, 200)
        self.assertEqual(run.call_args_list[-2:], [enter, esc])
        run.side_effect = subprocess.CalledProcessError(1, "osascript")
        self.assertEqual(self.request("/api/key", {"key": "esc"}).status, 503)
