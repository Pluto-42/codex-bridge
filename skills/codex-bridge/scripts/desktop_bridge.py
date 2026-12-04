import contextlib
import datetime
import hashlib
import json
import os
import pathlib
import queue
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
import uuid


DESKTOP_APP = "com.openai.codex" if os.name != "nt" else "ChatGPT"
INTERACTIVE_SOURCES = ("vscode", "cli")
COMPOSER_NAMES = {"Do anything", "Work with Codex", "Ask anything"}
DESKTOP_INPUT_LIMIT = 128 * 1024
QUEUE_INLINE_CHAR_LIMIT = 6000
QUEUE_INLINE_BYTE_LIMIT = 12000
RELAY_PROTOCOL_VERSION = 1
RELAY_MAX_REQUEST_FRAME_BYTES = 128 * 1024
RELAY_MAX_RESPONSE_FRAME_BYTES = 8 * 1024 * 1024
RELAY_INLINE_BYTE_LIMIT = 96 * 1024
RELAY_SOCKET_NAME = "codex-bridge-relay.sock"
WINDOWS_RELAY_SOCKET = r"\\.\pipe\LOCAL\codex-bridge-relay"
UUID_PATTERN = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)


def codex_home() -> pathlib.Path:
    raw = os.environ.get("CODEX_HOME")
    if raw:
        return pathlib.Path(raw).expanduser()
    return pathlib.Path.home() / ".codex"


def relay_socket_path() -> str:
    override = os.environ.get("CODEX_BRIDGE_RELAY_SOCKET")
    if override:
        return override
    if os.name == "nt":
        return WINDOWS_RELAY_SOCKET
    return str(codex_home() / RELAY_SOCKET_NAME)


class RelayDispatchError(RuntimeError):
    def __init__(self, message: str, code: str = "RELAY_FAILED", definitely_unsent: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.definitely_unsent = definitely_unsent


def relay_request(
    operation: str,
    arguments: dict | None = None,
    timeout: float = 30.0,
    socket_path: str | None = None,
) -> dict:
    target = socket_path or relay_socket_path()
    frame = (
        json.dumps(
            {"v": RELAY_PROTOCOL_VERSION, "operation": operation, "arguments": arguments or {}},
            ensure_ascii=False,
        )
        + "\n"
    ).encode("utf-8")
    if len(frame) > RELAY_MAX_REQUEST_FRAME_BYTES:
        raise RelayDispatchError("消息超过 Codex 原生中继帧大小上限", "RELAY_MESSAGE_TOO_LARGE", definitely_unsent=True)

    dispatched = False
    raw_line = b""
    if os.name == "nt":
        try:
            with open(target, "r+b", buffering=0) as pipe:
                pipe.write(frame)
                dispatched = True
                chunks: list[bytes] = []
                total = 0
                while True:
                    chunk = pipe.read(65536)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    total += len(chunk)
                    if total > RELAY_MAX_RESPONSE_FRAME_BYTES:
                        raise RelayDispatchError("Codex 原生中继响应超过大小上限", "RESPONSE_TOO_LARGE", definitely_unsent=False)
                    if b"\n" in chunk:
                        break
                raw_line = b"".join(chunks).split(b"\n", 1)[0]
        except OSError as error:
            raise RelayDispatchError(
                f"无法连接 Codex 原生中继 {target}：{error}",
                "RELAY_DELIVERY_UNCONFIRMED" if dispatched else "RELAY_UNREACHABLE",
                definitely_unsent=not dispatched,
            ) from error
    else:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            sock.connect(target)
            sock.sendall(frame)
            dispatched = True
            chunks = []
            total = 0
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
                if total > RELAY_MAX_RESPONSE_FRAME_BYTES:
                    raise RelayDispatchError("Codex 原生中继响应超过大小上限", "RESPONSE_TOO_LARGE", definitely_unsent=False)
                if b"\n" in chunk:
                    break
            raw_line = b"".join(chunks).split(b"\n", 1)[0]
        except TimeoutError as error:
            raise RelayDispatchError(
                f"等待 Codex 原生中继响应超时（{timeout}s）：{target}",
                "RELAY_TIMEOUT" if dispatched else "RELAY_UNREACHABLE",
                definitely_unsent=not dispatched,
            ) from error
        except OSError as error:
            raise RelayDispatchError(
                f"无法连接 Codex 原生中继 {target}：{error}",
                "RELAY_DELIVERY_UNCONFIRMED" if dispatched else "RELAY_UNREACHABLE",
                definitely_unsent=not dispatched,
            ) from error
        finally:
            sock.close()

    if not raw_line:
        raise RelayDispatchError(
            f"Codex 原生中继连接提前关闭：{target}",
            "RELAY_DELIVERY_UNCONFIRMED" if dispatched else "RELAY_UNREACHABLE",
            definitely_unsent=not dispatched,
        )
    response = json.loads(raw_line.decode("utf-8"))
    if response.get("ok") is True:
        return response
    err = response.get("error") or {}
    raise RelayDispatchError(
        err.get("message") or "Codex 原生中继执行失败",
        code=err.get("code") or "NATIVE_DISPATCH_FAILED",
        definitely_unsent=(err.get("sent") is False),
    )


def is_native_relay_available(timeout: float = 3.0, socket_path: str | None = None) -> bool:
    target = socket_path or relay_socket_path()
    if os.name != "nt" and not os.path.exists(target):
        return False
    try:
        response = relay_request("ping", {}, timeout=timeout, socket_path=target)
        return response.get("ok") is True
    except Exception:
        return False


def thread_url(thread_id: str) -> str:
    return f"codex://threads/{uuid.UUID(thread_id)}"


def normalize_path(value: str | pathlib.Path) -> pathlib.Path:
    text = str(value)
    if os.name == "nt" and text.startswith("\\\\?\\"):
        text = text[4:]
    return pathlib.Path(text).expanduser().resolve()


def same_path(a: str | pathlib.Path, b: str | pathlib.Path) -> bool:
    pa = normalize_path(a)
    pb = normalize_path(b)
    if os.name == "nt":
        return os.path.normcase(str(pa)) == os.path.normcase(str(pb))
    return pa == pb


def open_desktop(url: str) -> None:
    if os.name == "nt":
        os.startfile(url)
    else:
        subprocess.run(["open", "-b", DESKTOP_APP, url], check=True, timeout=15)


def find_agent_desktop() -> str | None:
    command = shutil.which("agent-desktop")
    if not command and os.name != "nt":
        installed = pathlib.Path.home() / ".local" / "bin" / "agent-desktop"
        if os.access(installed, os.X_OK):
            command = str(installed)
    return command


def supports_queue(codex_bin: pathlib.Path) -> bool:
    try:
        completed = subprocess.run(
            [str(codex_bin), "queue", "--help"],
            capture_output=True,
            timeout=10,
            check=False,
        )
        return completed.returncode == 0
    except Exception:
        return False


def is_desktop_app_running() -> bool | None:
    try:
        if os.name == "nt":
            completed = subprocess.run(
                ["tasklist", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                check=False,
            )
            if completed.returncode != 0:
                return None
            lower = completed.stdout.lower()
            return ('"chatgpt.exe"' in lower) or ('"codex.exe"' in lower)
        completed = subprocess.run(
            ["pgrep", "-fi", r"(Codex|ChatGPT)\.app"],
            capture_output=True,
            timeout=5,
            check=False,
        )
        return completed.returncode == 0
    except Exception:
        return None


def desktop_command(*arguments: str, payload: bytes | None = None) -> dict:
    command = find_agent_desktop()
    if not command:
        raise FileNotFoundError("找不到 agent-desktop，请将已安装的可执行文件加入 PATH")
    result = subprocess.run(
        [command, *arguments], input=payload, capture_output=True, timeout=20,
    )
    if not result.stdout:
        raise RuntimeError(f"agent-desktop 未返回操作结果：{result.stderr.decode('utf-8', errors='replace').strip()}")
    response = json.loads(result.stdout)
    if not response["ok"]:
        error = response["error"]
        raise DesktopActionError(error)
    return response["data"]


class DesktopActionError(RuntimeError):
    def __init__(self, error: dict) -> None:
        super().__init__(f"桌面操作失败：{error.get('code')}；{error.get('message')}")
        self.not_delivered = error.get("disposition", {}).get("delivery") == "not_delivered"


def elements(node: dict):
    yield node
    for child in node.get("children", []):
        yield from elements(child)


def composer_view() -> tuple[list[dict], str]:
    snapshot = desktop_command("snapshot", "--app", DESKTOP_APP, "--compact", "--max-depth", "28")
    return list(elements(snapshot["tree"])), snapshot.get("window", {}).get("title", "")


def find_control(nodes: list[dict], role: str, names: set[str]) -> dict | None:
    matches = [node for node in nodes if node.get("role") == role
               and node.get("name") in names and node.get("ref_id")
               and "offscreen" not in (node.get("states") or [])]
    if len(matches) > 1:
        raise RuntimeError(f"桌面上有多个可能的 {role} 控件，请保留目标聊天窗口后重试")
    return matches[0] if matches else None


def wait_for_composer(is_existing_chat: bool, project_name: str, chat_name: str | None = None) -> tuple[list[dict], dict]:
    started = time.monotonic()
    deadline = started + 20
    while time.monotonic() < deadline:
        nodes, title = composer_view()
        if find_control(nodes, "button", {"Trust folder"}):
            raise RuntimeError("Codex 正在请求信任项目文件夹，请在桌面端处理后再发送")
        composer = find_control(nodes, "textfield", COMPOSER_NAMES)
        if not is_existing_chat:
            correct_chat = bool(find_control(nodes, "combobox", {f"Change project: {project_name}"}))
        else:
            title_matched = bool(
                chat_name and (
                    title == chat_name
                    or any(node.get("role") in {"window", "webarea"} and node.get("name") == chat_name for node in nodes)
                )
            )
            # 已有聊天已经校验过 chat ID 并通过 codex://threads/<id> 打开，标题匹配立即通过，未匹配则在窗口就绪后直接放行
            correct_chat = title_matched or (time.monotonic() - started >= 1.5)
        if correct_chat and composer:
            return nodes, composer
        time.sleep(0.35)
    raise TimeoutError(f"未能确认 Codex 已打开 {chat_name or project_name}，请核对项目名称或聊天链接")


class HistoryClient:
    def __init__(self, codex_bin: pathlib.Path, cwd: pathlib.Path) -> None:
        self.codex_bin = codex_bin
        self.cwd = normalize_path(cwd)
        self.next_id = 0
        self.messages = queue.Queue()

    def __enter__(self):
        self.process = subprocess.Popen(
            [str(self.codex_bin), "app-server", "--listen", "stdio://"],
            cwd=self.cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            encoding="utf-8", bufsize=1,
        )
        threading.Thread(target=self.read_messages, daemon=True).start()
        try:
            self.call("initialize", {
                "clientInfo": {"name": "codex-bridge", "title": "Codex Bridge", "version": "1.5.0"},
                "capabilities": {"experimentalApi": True},
            })
            self.write({"method": "initialized"})
        except Exception:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *_):
        if self.process.stdin and not self.process.stdin.closed:
            self.process.stdin.close()
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        if self.process.stdout and not self.process.stdout.closed:
            self.process.stdout.close()

    def read_messages(self) -> None:
        for line in self.process.stdout:
            self.messages.put(line)
        self.messages.put(None)

    def write(self, payload: dict) -> None:
        self.process.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.process.stdin.flush()

    def call(self, method: str, params: dict) -> dict:
        self.next_id += 1
        self.write({"id": self.next_id, "method": method, "params": params})
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                line = self.messages.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty as error:
                raise TimeoutError(f"Codex 会话接口未响应：{method}") from error
            if line is None:
                raise RuntimeError(f"Codex 会话接口已经关闭：{method}")
            message = json.loads(line)
            if message.get("id") != self.next_id:
                continue
            if "error" in message:
                raise RuntimeError(f"{method}：{message['error']['message']}")
            return message["result"]
        raise TimeoutError(f"Codex 会话接口未响应：{method}")

    def thread(self, thread_id: str) -> dict:
        return self.call("thread/read", {"threadId": thread_id, "includeTurns": False})["thread"]

    def recent_threads(self, limit: int = 20, all_projects: bool = False) -> list[dict]:
        params = {
            "limit": limit,
            "sortKey": "updated_at",
            "modelProviders": [],
            "sourceKinds": list(INTERACTIVE_SOURCES),
            "useStateDbOnly": True,
        }
        if not all_projects:
            params["cwd"] = [str(self.cwd)]
        data = self.call("thread/list", params)["data"]
        if not data and not all_projects and os.name == "nt":
            # Windows 上如果 state DB 中的盘符大小写或 \\?\ 前缀不同，退回本地路径规范化匹配
            fallback_params = {
                "limit": max(limit, 50),
                "sortKey": "updated_at",
                "modelProviders": [],
                "sourceKinds": list(INTERACTIVE_SOURCES),
                "useStateDbOnly": True,
            }
            fallback = self.call("thread/list", fallback_params)["data"]
            data = [
                item for item in fallback
                if item.get("cwd") and same_path(item["cwd"], self.cwd)
            ][:limit]
        return data

    def turns(self, thread_id: str, limit: int, cursor: str | None = None) -> dict:
        params = {"threadId": thread_id, "limit": limit, "itemsView": "full"}
        if cursor:
            params["cursor"] = cursor
        return self.call("thread/turns/list", params)

    def trust_project(self, cwd: pathlib.Path) -> dict:
        canonical = normalize_path(cwd)
        key_path = f"projects.{json.dumps(str(canonical))}.trust_level"
        return self.call(
            "config/value/write",
            {
                "keyPath": key_path,
                "value": "trusted",
                "mergeStrategy": "upsert",
            },
        )

    def project_list(self, limit: int = 200) -> list[dict]:
        result = self.call("project/list", {"limit": limit})
        return result.get("data") or result.get("projects") or []

    def project_create(self, name: str, root_path: pathlib.Path) -> dict:
        return self.call(
            "project/create",
            {
                "idempotencyKey": str(uuid.uuid4()),
                "name": name,
                "roots": [{"path": str(normalize_path(root_path))}],
            },
        )

    def thread_start(
        self,
        cwd: pathlib.Path,
        project_id: str | None = None,
        sandbox: str = "workspace-write",
        approval_policy: str = "never",
    ) -> dict:
        params = {
            "cwd": str(normalize_path(cwd)),
            "approvalPolicy": approval_policy,
            "sandbox": sandbox,
        }
        if project_id:
            params["projectId"] = project_id
        return self.call("thread/start", params)

    def thread_set_name(self, thread_id: str, name: str) -> dict:
        return self.call("thread/name/set", {"threadId": thread_id, "name": name})

    def thread_unsubscribe(self, thread_id: str) -> dict:
        return self.call("thread/unsubscribe", {"threadId": thread_id})


def create_desktop_thread_via_app_server(
    codex_bin: pathlib.Path,
    cwd: pathlib.Path,
    title: str | None = None,
    project_name: str | None = None,
    sandbox: str = "workspace-write",
    trust_folder: bool = True,
) -> dict:
    canonical = normalize_path(cwd)
    trusted = False
    project_id = None
    project_created = False
    # 独立短生命周期 app-server 创建线程后立刻退出，确保释放写入锁供桌面端接管
    with HistoryClient(codex_bin, canonical) as client:
        if trust_folder:
            client.trust_project(canonical)
            trusted = True
        try:
            projects = client.project_list(limit=200)
            matched = next(
                (
                    item
                    for item in projects
                    if any(
                        isinstance(root, dict)
                        and isinstance(root.get("path"), str)
                        and same_path(root["path"], canonical)
                        for root in (item.get("roots") or [])
                    )
                ),
                None,
            )
            if matched and matched.get("id"):
                project_id = matched["id"]
            else:
                created = client.project_create(project_name or canonical.name, canonical)
                project_id = (created.get("project") or {}).get("id")
                project_created = bool(project_id)
        except Exception:
            project_id = None

        started = client.thread_start(
            cwd=canonical,
            project_id=project_id,
            sandbox=sandbox,
            approval_policy="never",
        )
        thread_id = (started.get("thread") or {}).get("id")
        if not thread_id:
            raise RuntimeError("codex app-server 未返回新建线程 ID")
        if title:
            client.thread_set_name(thread_id, title)
        with contextlib.suppress(Exception):
            client.thread_unsubscribe(thread_id)
    return {
        "thread_id": thread_id,
        "project_id": project_id,
        "project_created": project_created,
        "trusted": trusted,
        "cwd": str(canonical),
    }


def _format_epoch_iso(epoch: int | float | None) -> str | None:
    if epoch is None:
        return None
    try:
        return datetime.datetime.fromtimestamp(epoch).astimezone().isoformat()
    except Exception:
        return None


def list_desktop_threads(
    codex_bin: pathlib.Path,
    cwd: pathlib.Path,
    limit: int = 20,
    all_projects: bool = False,
) -> list[dict]:
    with HistoryClient(codex_bin, cwd) as history:
        raw_threads = history.recent_threads(limit=limit, all_projects=all_projects)
    formatted: list[dict] = []
    for item in raw_threads:
        tid = item["id"]
        formatted.append({
            "thread_id": tid,
            "name": item.get("name"),
            "chat_url": thread_url(tid),
            "cwd": item.get("cwd"),
            "source": item.get("source"),
            "originator": item.get("originator"),
            "model": item.get("model"),
            "reasoning_effort": item.get("reasoningEffort"),
            "preview": item.get("preview"),
            "created_at": item.get("createdAt"),
            "updated_at": item.get("updatedAt"),
            "updated_at_iso": _format_epoch_iso(item.get("updatedAt")),
        })
    return formatted


def user_text(turn: dict) -> list[str]:
    return [part["text"] for item in turn["items"] if item["type"] == "userMessage"
            for part in item["content"] if part["type"] == "text"]


def extract_final_answers(turn: dict) -> list[str]:
    final_answers = [
        item["text"]
        for item in turn.get("items", [])
        if item.get("type") == "agentMessage"
        and item.get("phase") == "final_answer"
        and (item.get("text") or "").strip()
    ]
    if final_answers:
        return final_answers
    if turn.get("status") == "completed":
        return [
            item["text"]
            for item in turn.get("items", [])
            if item.get("type") == "agentMessage"
            and item.get("phase") is None
            and (item.get("text") or "").strip()
        ]
    return []


def validate_thread(thread: dict, cwd: pathlib.Path) -> None:
    if not same_path(thread["cwd"], cwd):
        raise ValueError("聊天所属目录与 --cwd 不一致，请核对所选项目")
    if thread["source"] not in INTERACTIVE_SOURCES:
        raise ValueError("此会话由 codex exec 创建，请在桌面端执行 Fork chat，再用 --thread-id 指定分支")


@contextlib.contextmanager
def desktop_lock(path: pathlib.Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab+") as handle:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            try:
                yield
            finally:
                handle.seek(0)
                with contextlib.suppress(OSError):
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                yield
            finally:
                with contextlib.suppress(OSError):
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def find_delivery(client: HistoryClient, pending: dict) -> tuple[str, dict] | None:
    thread_ids = ([pending["thread_id"]] if pending["thread_id"] else
                  [thread["id"] for thread in client.recent_threads()
                   if pending["marker"] in thread.get("preview", "")])
    for thread_id in thread_ids:
        cursor = None
        while True:
            page = client.turns(thread_id, 8, cursor)
            for turn in page["data"]:
                if any(pending["marker"] in text for text in user_text(turn)):
                    return thread_id, turn
                if turn["id"] == pending.get("previous_turn_id"):
                    return None
            cursor = page.get("nextCursor")
            if not cursor:
                break
    return None


def build_desktop_message(
    marker: str,
    request_file: pathlib.Path,
    raw_message: bytes,
    request_hash: str,
    sandbox: str,
    transport: str,
) -> tuple[str, bool]:
    header = f"Gemini · {marker}\n原文文件 {request_file}\n\n"
    scope = "\n\n本轮仅讨论或读取项目内容，请勿修改文件。" if sandbox == "read-only" else ""
    body = raw_message.decode("utf-8")
    full_message = header + body + scope
    if transport == "queue":
        if (
            len(full_message) > QUEUE_INLINE_CHAR_LIMIT
            or len(full_message.encode("utf-8")) > QUEUE_INLINE_BYTE_LIMIT
        ):
            compact = (
                header
                + f"本轮交接正文较长（{len(raw_message)} 字节，SHA-256: {request_hash[:12]}），"
                + "已完整无损写入上述 UTF-8 文件。请先完整读取上述原文文件，再严格按其中的全部要求处理并回复。"
                + scope
            )
            return compact, True
        return full_message, False

    if transport == "relay":
        if len(full_message.encode("utf-8")) > RELAY_INLINE_BYTE_LIMIT:
            compact = (
                header
                + f"本轮交接正文较长（{len(raw_message)} 字节，SHA-256: {request_hash[:12]}），"
                + "已完整无损写入上述 UTF-8 文件。请先完整读取上述原文文件，再严格按其中的全部要求处理并回复。"
                + scope
            )
            return compact, True
        return full_message, False

    if len(full_message.encode("utf-8")) > DESKTOP_INPUT_LIMIT:
        compact = header + "请先完整读取上述 UTF-8 原文文件，再处理其中的请求。" + scope
        return compact, True
    return full_message, False


def format_available_threads_hint(threads: list[dict], cwd: pathlib.Path) -> str:
    if not threads:
        return (
            f"当前项目（{cwd}）在 Codex 桌面端中还没有已存在的可见聊天。\n"
            f"可传入 `--new-chat`（或 `--create-dir`）直接创建新的桌面可见聊天，或在 Codex 桌面端启用 codex-bridge-relay 后自动创建；\n"
            f"也可先在 Codex 桌面端打开目录 {cwd} 并新建聊天，再运行 `codex_bridge.py threads --cwd <项目目录>` 获取 UUID 并传入 `--thread-id`。"
        )
    lines = [
        f"原生队列模式（codex queue）需要指定已有桌面聊天的 --thread-id，或传入 --new-chat 创建新聊天。当前项目（{cwd}）已发现以下可见聊天："
    ]
    for item in threads[:8]:
        tid = item["id"]
        name = item.get("name") or item.get("preview") or "(未命名)"
        model = item.get("model") or "unknown"
        effort = item.get("reasoningEffort")
        model_desc = f"{model} ({effort})" if effort else model
        lines.append(f"  - {name} | --thread-id {tid} | 模型: {model_desc} | {thread_url(tid)}")
    lines.append("请选择一个聊天并传入 `--thread-id <UUID>`（复用同一 `--session-dir` 后无需重复传入），或传入 `--new-chat` 新建可见聊天。")
    return "\n".join(lines)


def resolve_desktop_transport(
    codex_bin: pathlib.Path,
    selected_id: str | None,
    requested_transport: str,
    history: HistoryClient,
    cwd: pathlib.Path,
    allow_create: bool = False,
) -> str:
    relay_ok = is_native_relay_available()
    queue_ok = supports_queue(codex_bin)

    if requested_transport == "relay":
        if not relay_ok:
            raise RuntimeError(
                f"未检测到运行中的 Codex 原生中继（{relay_socket_path()}），请确认 Codex 桌面端已启动并加载 codex-bridge-relay"
            )
        return "relay"

    if requested_transport == "queue":
        if not queue_ok:
            raise RuntimeError(f"当前 Codex CLI（{codex_bin}）不支持 `codex queue` 命令，请升级 Codex 桌面端")
        if not selected_id and not allow_create:
            raise ValueError(format_available_threads_hint(history.recent_threads(), cwd))
        return "queue"

    if requested_transport == "ui":
        return "ui"

    # auto: 已有聊天优先走零依赖官方 codex queue，其次走原生中继
    if selected_id:
        if queue_ok:
            return "queue"
        if relay_ok:
            return "relay"
        if os.name != "nt" and find_agent_desktop():
            return "ui"
        raise RuntimeError(
            f"当前 Codex CLI（{codex_bin}）不支持 `codex queue`，原生中继不可用，且未找到可用的 agent-desktop"
        )

    # 未指定 --thread-id（新建可见聊天）：优先通过原生中继无干扰创建并立即激活
    if relay_ok:
        return "relay"
    if allow_create and queue_ok:
        return "queue"
    if os.name != "nt" and find_agent_desktop():
        return "ui"
    raise ValueError(format_available_threads_hint(history.recent_threads(), cwd))


def submit_relay_message(
    cwd: pathlib.Path,
    thread_id: str,
    message: str,
    state: dict,
    pending: dict,
    save_state,
    open_chat: bool = False,
) -> None:
    pending["transport"] = "relay"
    pending["dispatched_at"] = datetime.datetime.now().astimezone().isoformat()
    state["pending"] = pending
    state["cwd"] = str(cwd)
    state["backend"] = "desktop"
    state["codex_thread_id"] = thread_id
    save_state()

    try:
        relay_request(
            "send_message_to_thread",
            {"threadId": thread_id, "prompt": message},
            timeout=30.0,
        )
    except RelayDispatchError as error:
        if error.definitely_unsent:
            state.pop("pending", None)
            save_state()
        raise

    if open_chat:
        with contextlib.suppress(Exception):
            open_desktop(thread_url(thread_id))


def submit_queue_message(
    codex_bin: pathlib.Path,
    cwd: pathlib.Path,
    thread_id: str,
    message: str,
    state: dict,
    pending: dict,
    save_state,
    open_chat: bool = False,
) -> str | None:
    pending["transport"] = "queue"
    pending["queued_at"] = datetime.datetime.now().astimezone().isoformat()
    state["pending"] = pending
    state["cwd"] = str(cwd)
    state["backend"] = "desktop"
    save_state()

    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    # 严禁传 --resume：Codex 桌面端会自动消费 queue_1.sqlite，传 --resume 在无独立 daemon 时会误报警告或非零退出
    cmd = [
        str(codex_bin),
        "queue",
        "-C",
        str(cwd),
        "--thread",
        thread_id,
        "--message",
        message,
    ]
    completed = subprocess.run(
        cmd,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        timeout=30,
        check=False,
    )
    stdout_text = (completed.stdout or b"").decode("utf-8", errors="replace").strip()
    stderr_text = (completed.stderr or b"").decode("utf-8", errors="replace").strip()
    combined = "\n".join(part for part in (stdout_text, stderr_text) if part)

    if completed.returncode != 0:
        if "queued message" not in combined.lower():
            state.pop("pending", None)
            save_state()
            raise RuntimeError(
                f"codex queue 投递失败（退出码 {completed.returncode}）：{combined or '无错误输出'}"
            )

    queue_id = None
    for match in UUID_PATTERN.findall(combined):
        if match.lower() != thread_id.lower():
            queue_id = match
            break
    if queue_id:
        pending["queue_id"] = queue_id
    state["codex_thread_id"] = thread_id
    save_state()

    if open_chat:
        with contextlib.suppress(Exception):
            open_desktop(thread_url(thread_id))

    return queue_id


def submit_message(url, is_existing_chat, chat_name, project_name, message, state, pending, cwd, save_state) -> None:
    open_desktop(url)
    nodes, composer = wait_for_composer(is_existing_chat, project_name, chat_name)
    if find_control(nodes, "button", {"Stop"}):
        raise RuntimeError("目标聊天正在回复，请等本轮完成后再发送")
    if (composer.get("value") or "").strip() not in ("", composer["name"]):
        raise RuntimeError("目标聊天已有未发送的草稿，请先处理草稿")
    desktop_command("set-value", composer["ref_id"], "--stdin", payload=message.encode("utf-8"))
    nodes, composer = wait_for_composer(is_existing_chat, project_name, chat_name)
    displayed = (composer.get("value") or "").replace("\r\n", "\n")
    if displayed.rstrip("\n") != message.replace("\r\n", "\n").rstrip("\n"):
        raise RuntimeError("桌面输入框内容与交接原文不一致，消息仍在草稿中")
    send = find_control(nodes, "button", {"Send", "Send message", "Send prompt"})
    if not send or "disabled" in send.get("states", []) or find_control(nodes, "button", {"Stop"}):
        raise RuntimeError("目标聊天暂时无法发送，消息仍在草稿中")
    pending["transport"] = "ui"
    state["pending"] = pending
    state["cwd"] = str(cwd)
    state["backend"] = "desktop"
    save_state()
    try:
        desktop_command("click", send["ref_id"])
    except DesktopActionError as error:
        if error.not_delivered:
            state.pop("pending", None)
            save_state()
        raise


def send_desktop(args, codex_bin, cwd, session_dir, state, request_file, response_file, save_state, ui_lock) -> dict:
    raw_message = request_file.read_bytes()
    request_hash = hashlib.sha256(raw_message).hexdigest()
    selected_id = args.thread_id or state.get("codex_thread_id")
    pending = state.get("pending")
    requested_transport = getattr(args, "transport", "auto") or "auto"
    no_wait = bool(getattr(args, "no_wait", False))
    open_chat = bool(getattr(args, "open", False))
    allow_create = bool(
        getattr(args, "new_chat", False)
        or getattr(args, "create_dir", False)
        or getattr(args, "title", None)
    )

    with HistoryClient(codex_bin, cwd) as history:
        if pending:
            if pending["request_sha256"] != request_hash or args.thread_id not in (None, pending["thread_id"]):
                raise ValueError("上一条消息仍待核实，请使用原消息文件续接，避免重复发送")
            transport = pending.get("transport", "queue")
            referenced_only = bool(pending.get("referenced_only", False))
            queue_id = pending.get("queue_id")
            project_id = pending.get("project_id")
            thread_created = bool(pending.get("thread_created", False))
        else:
            transport = resolve_desktop_transport(
                codex_bin, selected_id, requested_transport, history, cwd, allow_create=allow_create,
            )
            chat_name = None
            is_existing_chat = bool(selected_id)
            project_id = None
            thread_created = False
            if selected_id:
                thread = history.thread(selected_id)
                validate_thread(thread, cwd)
                chat_name = thread.get("name")
                url = thread_url(selected_id)
            elif transport in ("relay", "queue"):
                created_meta = create_desktop_thread_via_app_server(
                    codex_bin,
                    cwd,
                    title=getattr(args, "title", None),
                    project_name=getattr(args, "project_name", None),
                    sandbox=args.sandbox,
                    trust_folder=not bool(getattr(args, "no_trust", False)),
                )
                selected_id = created_meta["thread_id"]
                project_id = created_meta["project_id"]
                thread_created = True
                url = thread_url(selected_id)
            else:
                url = "codex://threads/new?" + urllib.parse.urlencode({"path": str(cwd)})
            pending = {
                "thread_id": selected_id,
                "request_sha256": request_hash,
                "marker": uuid.uuid4().hex,
                "transport": transport,
                "project_id": project_id,
                "thread_created": thread_created,
            }
            if selected_id and is_existing_chat:
                recent = history.turns(selected_id, 1)["data"]
                pending["previous_turn_id"] = recent[0]["id"] if recent else None
            message, referenced_only = build_desktop_message(
                pending["marker"], request_file, raw_message, request_hash, args.sandbox, transport,
            )
            pending["referenced_only"] = referenced_only
            queue_id = None
            if transport == "relay":
                submit_relay_message(
                    cwd, selected_id, message, state, pending, save_state, open_chat=open_chat,
                )
            elif transport == "queue":
                queue_id = submit_queue_message(
                    codex_bin, cwd, selected_id, message, state, pending, save_state, open_chat=open_chat,
                )
            else:
                with desktop_lock(ui_lock):
                    submit_message(
                        url, is_existing_chat, chat_name, args.project_name or cwd.name,
                        message, state, pending, cwd, save_state,
                    )

        if no_wait:
            # 立即做一次非阻塞检查：若极快已完成直接落盘，否则返回 queued 回执供后续追踪
            delivery = find_delivery(history, pending)
            if delivery:
                thread_id, turn = delivery
                if pending["thread_id"] != thread_id:
                    validate_thread(history.thread(thread_id), cwd)
                    pending["thread_id"] = thread_id
                    save_state()
                if turn["status"] == "completed":
                    answers = extract_final_answers(turn)
                    if answers:
                        response_file.write_bytes("\n\n".join(answers).encode("utf-8"))
                        state.pop("pending", None)
                        return {
                            "status": "ok",
                            "thread_id": thread_id,
                            "turn_id": turn["id"],
                            "transport": transport,
                            "queue_id": queue_id,
                            "project_id": project_id,
                            "thread_created": thread_created,
                            "referenced_only": referenced_only,
                        }
            return {
                "status": "queued",
                "thread_id": pending.get("thread_id"),
                "turn_id": None,
                "transport": transport,
                "queue_id": queue_id,
                "project_id": project_id,
                "thread_created": thread_created,
                "marker": pending["marker"],
                "referenced_only": referenced_only,
            }

        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline:
            delivery = find_delivery(history, pending)
            if delivery:
                thread_id, turn = delivery
                if pending["thread_id"] != thread_id:
                    validate_thread(history.thread(thread_id), cwd)
                    pending["thread_id"] = thread_id
                    save_state()
                if turn["status"] == "completed":
                    answers = extract_final_answers(turn)
                    if answers:
                        response_file.write_bytes("\n\n".join(answers).encode("utf-8"))
                        state.pop("pending", None)
                        return {
                            "status": "ok",
                            "thread_id": thread_id,
                            "turn_id": turn["id"],
                            "transport": transport,
                            "queue_id": queue_id,
                            "project_id": project_id,
                            "thread_created": thread_created,
                            "referenced_only": referenced_only,
                        }
                # 读取进程无法判断桌面端是否仍在运行，暂时读到 interrupted 时继续等待。
                finished = turn["status"] in {"failed", "completed"} or (
                    turn["status"] == "interrupted" and turn.get("completedAt") is not None
                )
                if finished:
                    state["codex_thread_id"] = thread_id
                    state["backend"] = "desktop"
                    state.pop("pending", None)
                    save_state()
                    raise RuntimeError(f"桌面聊天本轮状态为 {turn['status']}，没有可读取的最终回复。请查看 {thread_url(thread_id)}")
            time.sleep(1.25)

    location = thread_url(pending["thread_id"]) if pending["thread_id"] else str(session_dir)
    desktop_hint = ""
    if is_desktop_app_running() is False:
        desktop_hint = "（检测到 Codex 桌面端当前未运行，请打开 Codex 桌面端后它会自动消费排队消息）"
    raise TimeoutError(
        f"桌面聊天回复尚未确认{desktop_hint}。请查看 {location}，使用原消息再次运行以读取结果"
    )


def read_history(codex_bin: pathlib.Path, cwd: pathlib.Path, thread_id: str, after: str | None) -> dict:
    turns = []
    cursor = None
    with HistoryClient(codex_bin, cwd) as history:
        validate_thread(history.thread(thread_id), cwd)
        while True:
            page = history.turns(thread_id, 12, cursor)
            for turn in page["data"]:
                if turn["id"] == after:
                    return {"thread_id": thread_id, "turns": turns[::-1]}
                messages = []
                for item in turn.get("items", []):
                    if item.get("type") == "userMessage":
                        messages.append({"role": "user", "content": item["content"]})
                    elif item.get("type") == "agentMessage" and item.get("phase") == "final_answer":
                        messages.append({"role": "assistant", "text": item["text"]})
                if not any(msg["role"] == "assistant" for msg in messages) and turn.get("status") == "completed":
                    for answer in extract_final_answers(turn):
                        messages.append({"role": "assistant", "text": answer})
                turns.append({
                    "id": turn["id"],
                    "status": turn["status"],
                    "messages": messages,
                })
            cursor = page.get("nextCursor")
            if not cursor:
                break
    if after:
        raise ValueError("找不到 --after 指定的轮次，请核对会话编号")
    return {"thread_id": thread_id, "turns": turns[::-1]}
