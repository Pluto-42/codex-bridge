import contextlib
import hashlib
import json
import os
import pathlib
import queue
import shutil
import subprocess
import threading
import time
import urllib.parse
import uuid


DESKTOP_APP = "com.openai.codex" if os.name != "nt" else "ChatGPT"
INTERACTIVE_SOURCES = ("vscode", "cli")
COMPOSER_NAMES = {"Do anything", "Work with Codex", "Ask anything"}
DESKTOP_INPUT_LIMIT = 128 * 1024


def thread_url(thread_id: str) -> str:
    return f"codex://threads/{uuid.UUID(thread_id)}"


def open_desktop(url: str) -> None:
    if os.name == "nt":
        os.startfile(url)
    else:
        subprocess.run(["open", "-b", DESKTOP_APP, url], check=True, timeout=15)


def desktop_command(*arguments: str, payload: bytes | None = None) -> dict:
    command = shutil.which("agent-desktop")
    if not command and os.name != "nt":
        installed = pathlib.Path.home() / ".local" / "bin" / "agent-desktop"
        if os.access(installed, os.X_OK):
            command = str(installed)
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
        self.cwd = cwd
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
                "clientInfo": {"name": "codex-bridge", "title": "Codex Bridge", "version": "1.1.0"},
                "capabilities": {"experimentalApi": True},
            })
            self.write({"method": "initialized"})
        except Exception:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *_):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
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

    def recent_threads(self) -> list[dict]:
        return self.call("thread/list", {
            "cwd": [str(self.cwd)], "limit": 20, "sortKey": "updated_at", "modelProviders": [],
            "sourceKinds": list(INTERACTIVE_SOURCES), "useStateDbOnly": True,
        })["data"]

    def turns(self, thread_id: str, limit: int, cursor: str | None = None) -> dict:
        params = {"threadId": thread_id, "limit": limit, "itemsView": "full"}
        if cursor:
            params["cursor"] = cursor
        return self.call("thread/turns/list", params)


def user_text(turn: dict) -> list[str]:
    return [part["text"] for item in turn["items"] if item["type"] == "userMessage"
            for part in item["content"] if part["type"] == "text"]


def validate_thread(thread: dict, cwd: pathlib.Path) -> None:
    if pathlib.Path(thread["cwd"]).resolve() != cwd:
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
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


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
    state["pending"] = pending
    state["cwd"] = str(cwd)
    save_state()
    try:
        desktop_command("click", send["ref_id"])
    except DesktopActionError as error:
        if error.not_delivered:
            state.pop("pending")
            save_state()
        raise


def send_desktop(args, codex_bin, cwd, session_dir, state, request_file, response_file, save_state, ui_lock) -> tuple[str, str]:
    raw_message = request_file.read_bytes()
    request_hash = hashlib.sha256(raw_message).hexdigest()
    selected_id = args.thread_id or state.get("codex_thread_id")
    pending = state.get("pending")
    with HistoryClient(codex_bin, cwd) as history:
        if pending:
            if pending["request_sha256"] != request_hash or args.thread_id not in (None, pending["thread_id"]):
                raise ValueError("上一条消息仍待核实，请使用原消息文件续接，避免重复发送")
        else:
            chat_name = None
            is_existing_chat = bool(selected_id)
            if selected_id:
                thread = history.thread(selected_id)
                validate_thread(thread, cwd)
                chat_name = thread.get("name")
                url = thread_url(selected_id)
            else:
                url = "codex://threads/new?" + urllib.parse.urlencode({"path": str(cwd)})
            pending = {
                "thread_id": selected_id, "request_sha256": request_hash,
                "marker": uuid.uuid4().hex,
            }
            if selected_id:
                recent = history.turns(selected_id, 1)["data"]
                pending["previous_turn_id"] = recent[0]["id"] if recent else None
            header = f"Gemini · {pending['marker']}\n原文文件 {request_file}\n\n"
            scope = "\n\n本轮仅讨论或读取项目内容，请勿修改文件。" if args.sandbox == "read-only" else ""
            message = header + raw_message.decode("utf-8") + scope
            if len(message.encode("utf-8")) > DESKTOP_INPUT_LIMIT:
                message = header + "请先完整读取上述 UTF-8 原文文件，再处理其中的请求。" + scope
            with desktop_lock(ui_lock):
                submit_message(url, is_existing_chat, chat_name, args.project_name or cwd.name, message, state, pending, cwd, save_state)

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
                    answers = [item["text"] for item in turn["items"]
                               if item["type"] == "agentMessage" and item.get("phase") == "final_answer"]
                    if answers and any(answer.strip() for answer in answers):
                        response_file.write_bytes("\n\n".join(answers).encode("utf-8"))
                        state.pop("pending")
                        return thread_id, turn["id"]
                # 读取进程无法判断桌面端是否仍在运行，暂时读到 interrupted 时继续等待。
                finished = turn["status"] in {"failed", "completed"} or (
                    turn["status"] == "interrupted" and turn.get("completedAt") is not None
                )
                if finished:
                    state["codex_thread_id"] = thread_id
                    state["backend"] = "desktop"
                    state.pop("pending")
                    save_state()
                    raise RuntimeError(f"桌面聊天本轮状态为 {turn['status']}，没有可读取的最终回复。请查看 {thread_url(thread_id)}")
            time.sleep(1.25)
    location = thread_url(pending["thread_id"]) if pending["thread_id"] else str(session_dir)
    raise TimeoutError(f"桌面聊天回复尚未确认。请查看 {location}，使用原消息再次运行以读取结果")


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
                turns.append({
                    "id": turn["id"], "status": turn["status"], "messages": [
                        {"role": "user", "content": item["content"]} if item["type"] == "userMessage"
                        else {"role": "assistant", "text": item["text"]}
                        for item in turn["items"] if item["type"] == "userMessage" or
                        (item["type"] == "agentMessage" and item.get("phase") == "final_answer")
                    ],
                })
            cursor = page.get("nextCursor")
            if not cursor:
                break
    if after:
        raise ValueError("找不到 --after 指定的轮次，请核对会话编号")
    return {"thread_id": thread_id, "turns": turns[::-1]}
