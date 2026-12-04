import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import threading
import unittest
import uuid

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
PLUGIN_ROOT = SCRIPT_DIR.parents[2]
sys.path.insert(0, str(SCRIPT_DIR))

import codex_bridge
import desktop_bridge


class LocalRelayTestServer:
    def __init__(self, sock_path: pathlib.Path) -> None:
        self.sock_path = sock_path
        self.received: list[dict] = []
        self._stop = threading.Event()
        self._server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._server.bind(str(sock_path))
        self._server.listen(8)
        self._server.settimeout(0.2)
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._server.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            with conn:
                raw = b""
                while b"\n" not in raw:
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    raw += chunk
                if not raw:
                    continue
                req = json.loads(raw.split(b"\n", 1)[0].decode("utf-8"))
                self.received.append(req)
                if req.get("operation") == "ping":
                    resp = {"ok": True, "v": 1, "result": {"pong": True}}
                elif req.get("operation") == "send_message_to_thread":
                    resp = {
                        "ok": True,
                        "v": 1,
                        "result": {
                            "accepted": True,
                            "threadId": req["arguments"]["threadId"],
                        },
                    }
                else:
                    resp = {
                        "ok": False,
                        "v": 1,
                        "error": {"code": "UNSUPPORTED", "message": "unsupported", "sent": False},
                    }
                conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))

    def close(self) -> None:
        self._stop.set()
        self._server.close()
        self._thread.join(timeout=2)
        self.sock_path.unlink(missing_ok=True)


class DesktopBridgeV15Tests(unittest.TestCase):
    def setUp(self) -> None:
        base = PLUGIN_ROOT / ".codex-bridge"
        base.mkdir(parents=True, exist_ok=True)
        self.work_dir = base / f"py-{uuid.uuid4().hex[:6]}"
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.prev_codex_home = os.environ.get("CODEX_HOME")
        self.prev_relay_sock = os.environ.get("CODEX_BRIDGE_RELAY_SOCKET")

    def tearDown(self) -> None:
        if self.prev_codex_home is None:
            os.environ.pop("CODEX_HOME", None)
        else:
            os.environ["CODEX_HOME"] = self.prev_codex_home
        if self.prev_relay_sock is None:
            os.environ.pop("CODEX_BRIDGE_RELAY_SOCKET", None)
        else:
            os.environ["CODEX_BRIDGE_RELAY_SOCKET"] = self.prev_relay_sock
        shutil.rmtree(self.work_dir, ignore_errors=True)

    def test_relay_socket_ping_and_send(self) -> None:
        if os.name == "nt":
            self.skipTest("Unix socket test runs on POSIX")
        sock_path = self.work_dir / "relay.sock"
        server = LocalRelayTestServer(sock_path)
        server.start()
        try:
            self.assertTrue(desktop_bridge.is_native_relay_available(socket_path=str(sock_path)))
            resp = desktop_bridge.relay_request(
                "send_message_to_thread",
                {"threadId": "019d0000-0000-7000-8000-000000000001", "prompt": "测试消息"},
                socket_path=str(sock_path),
            )
            self.assertTrue(resp["ok"])
            self.assertEqual(resp["result"]["accepted"], True)
            self.assertEqual(server.received[-1]["operation"], "send_message_to_thread")
        finally:
            server.close()

    def test_app_server_create_dir_trust_and_thread_start(self) -> None:
        codex_bin = codex_bridge.resolve_codex_binary()
        isolated_home = self.work_dir / "codex-home"
        isolated_home.mkdir(parents=True, exist_ok=True)
        os.environ["CODEX_HOME"] = str(isolated_home)

        brand_new_dir = self.work_dir / "new-proj"
        brand_new_dir.mkdir(parents=True, exist_ok=True)

        created = desktop_bridge.create_desktop_thread_via_app_server(
            codex_bin,
            brand_new_dir,
            title="Python 自动化新建聊天",
            project_name="new-proj",
            sandbox="workspace-write",
            trust_folder=True,
        )
        self.assertTrue(created["trusted"])
        self.assertTrue(created["thread_id"])
        config_text = (isolated_home / "config.toml").read_text(encoding="utf-8")
        self.assertIn(str(brand_new_dir.resolve()), config_text)
        self.assertIn('trust_level = "trusted"', config_text)

    def test_cli_send_create_dir_with_relay_no_wait(self) -> None:
        if os.name == "nt":
            self.skipTest("Unix socket test runs on POSIX")
        isolated_home = self.work_dir / "codex-home-cli"
        isolated_home.mkdir(parents=True, exist_ok=True)
        sock_path = self.work_dir / "cli-relay.sock"
        server = LocalRelayTestServer(sock_path)
        server.start()
        try:
            new_folder = self.work_dir / "auto-created-workspace"
            msg_file = self.work_dir / "msg.md"
            msg_file.write_text("请分析这个新建目录并准备初始化", encoding="utf-8")

            env = os.environ.copy()
            env["CODEX_HOME"] = str(isolated_home)
            env["CODEX_BRIDGE_RELAY_SOCKET"] = str(sock_path)
            completed = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_DIR / "codex_bridge.py"),
                    "send",
                    "--cwd",
                    str(new_folder),
                    "--create-dir",
                    "--new-chat",
                    "--title",
                    "自动新建目录聊天",
                    "--no-wait",
                    "--message-file",
                    str(msg_file),
                ],
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(completed.returncode, 0, msg=completed.stderr)
            receipt = json.loads(completed.stdout)
            self.assertEqual(receipt["status"], "queued")
            self.assertEqual(receipt["transport"], "relay")
            self.assertEqual(receipt["dir_created"], True)
            self.assertEqual(receipt["thread_created"], True)
            self.assertTrue(new_folder.is_dir())
            self.assertTrue(receipt["codex_thread_id"])
            send_calls = [item for item in server.received if item.get("operation") == "send_message_to_thread"]
            self.assertEqual(len(send_calls), 1)
            self.assertEqual(send_calls[0]["arguments"]["threadId"], receipt["codex_thread_id"])
        finally:
            server.close()


if __name__ == "__main__":
    unittest.main()
