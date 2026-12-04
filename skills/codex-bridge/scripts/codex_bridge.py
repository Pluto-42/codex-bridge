import argparse
import datetime
import hashlib
import json
import os
import pathlib
import platform
import re
import shutil
import subprocess
import sys
import uuid

from desktop_bridge import (
    DESKTOP_APP,
    HistoryClient,
    desktop_command,
    desktop_lock,
    find_agent_desktop,
    is_desktop_app_running,
    is_native_relay_available,
    list_desktop_threads,
    normalize_path,
    read_history,
    relay_socket_path,
    same_path,
    send_desktop,
    supports_queue,
    thread_url,
)


DEFAULT_SCRATCH_ROOT = (
    pathlib.Path.home()
    / ".gemini"
    / "antigravity"
    / "scratch"
    / "codex-bridge-sessions"
)


def configure_utf8_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")


def _parse_package_version(package_name: str) -> tuple[int, ...]:
    match = re.search(r"_(\d+(?:\.\d+)+)_", package_name)
    if not match:
        return (0,)
    return tuple(int(part) for part in match.group(1).split("."))


def _find_windows_appx_codex() -> list[pathlib.Path]:
    if os.name != "nt":
        return []
    import winreg
    key_path = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
    matches: list[tuple[tuple[int, ...], pathlib.Path]] = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as root:
            idx = 0
            while True:
                try:
                    name = winreg.EnumKey(root, idx)
                    idx += 1
                except OSError:
                    break
                if not name.startswith("OpenAI.Codex_"):
                    continue
                try:
                    with winreg.OpenKey(root, name) as sub:
                        folder, _ = winreg.QueryValueEx(sub, "PackageRootFolder")
                except OSError:
                    continue
                exe = pathlib.Path(folder) / "app" / "resources" / "codex.exe"
                if exe.is_file():
                    matches.append((_parse_package_version(name), exe.resolve()))
    except OSError:
        return []
    matches.sort(key=lambda item: item[0], reverse=True)
    return [exe for _, exe in matches]


def resolve_codex_binary(explicit_path: str | None = None) -> pathlib.Path:
    searched: list[str] = []

    if explicit_path:
        candidate = pathlib.Path(explicit_path).expanduser().resolve()
        searched.append(str(candidate))
        if candidate.is_file():
            return candidate
        raise FileNotFoundError(f"指定的 codex 可执行文件不存在: {candidate}")

    env_path = os.environ.get("CODEX_BRIDGE_BIN")
    if env_path:
        candidate = pathlib.Path(env_path).expanduser().resolve()
        searched.append(str(candidate))
        if candidate.is_file():
            return candidate
        raise FileNotFoundError(f"环境变量 CODEX_BRIDGE_BIN 指向的文件不存在: {candidate}")

    which_path = shutil.which("codex")
    if which_path:
        return pathlib.Path(which_path).resolve()
    searched.append("PATH:codex")

    if os.name == "nt":
        searched.append("HKCU:OpenAI.Codex_*/app/resources/codex.exe")
        appx_candidates = _find_windows_appx_codex()
        if appx_candidates:
            return appx_candidates[0]

        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            bin_root = pathlib.Path(local_app_data) / "OpenAI" / "Codex" / "bin"
            searched.append(str(bin_root / "*" / "codex.exe"))
            if bin_root.is_dir():
                candidates = sorted(
                    bin_root.glob("*/codex.exe"),
                    key=lambda item: item.stat().st_mtime,
                    reverse=True,
                )
                if candidates:
                    return candidates[0].resolve()

        sandbox_bin = pathlib.Path.home() / ".codex" / ".sandbox-bin" / "codex.exe"
        searched.append(str(sandbox_bin))
        if sandbox_bin.is_file():
            return sandbox_bin.resolve()
    else:
        mac_candidates = [
            pathlib.Path("/Applications/Codex.app/Contents/Resources/codex"),
            pathlib.Path("/Applications/Codex.app/Contents/Resources/codex-cli/bin/codex"),
            pathlib.Path.home() / "Applications" / "Codex.app" / "Contents" / "Resources" / "codex",
            pathlib.Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"),
            pathlib.Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"),
            pathlib.Path.home() / "Applications" / "ChatGPT.app" / "Contents" / "Resources" / "codex-cli" / "bin" / "codex",
            pathlib.Path.home() / ".codex" / ".sandbox-bin" / "codex",
        ]
        for candidate in mac_candidates:
            searched.append(str(candidate))
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return candidate.resolve()

    raise FileNotFoundError(
        "未找到本地 codex 可执行文件，已检查路径: " + ", ".join(searched)
    )


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_session_state(session_file: pathlib.Path) -> dict:
    if not session_file.exists():
        return {
            "codex_thread_id": None,
            "cwd": None,
            "sandbox": None,
            "model": None,
            "created_at": datetime.datetime.now().astimezone().isoformat(),
            "updated_at": None,
            "turns": [],
        }
    return json.loads(session_file.read_text(encoding="utf-8"))


def save_session_state(session_file: pathlib.Path, state: dict) -> None:
    state["updated_at"] = datetime.datetime.now().astimezone().isoformat()
    staged = session_file.with_name(f".session-{uuid.uuid4().hex}.json")
    try:
        staged.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        staged.replace(session_file)
    finally:
        staged.unlink(missing_ok=True)


def parse_events_jsonl(events_text: str) -> tuple[str | None, list[str]]:
    thread_id: str | None = None
    errors: list[str] = []

    for raw_line in events_text.splitlines():
        line = raw_line.strip()
        if not line or not line.startswith("{"):
            continue
        event = json.loads(line)
        event_type = event.get("type")
        if thread_id is None:
            found_id = event.get("thread_id") or event.get("session_id")
            if isinstance(found_id, str) and found_id:
                thread_id = found_id
        if event_type in ("error", "turn.failed"):
            message = event.get("message") or json.dumps(event, ensure_ascii=False)
            errors.append(str(message))

    return thread_id, errors


def build_codex_command(
    codex_bin: pathlib.Path,
    cwd: pathlib.Path,
    response_file: pathlib.Path,
    sandbox: str,
    thread_id: str | None,
    model: str | None,
    reasoning_effort: str | None,
    images: list[str],
    output_schema: str | None,
    skip_git_repo_check: bool,
) -> list[str]:
    if thread_id:
        cmd = [str(codex_bin), "exec", "resume"]
        if sandbox:
            cmd.extend(["-c", f'sandbox_mode="{sandbox}"'])
    else:
        cmd = [str(codex_bin), "exec", "-C", str(cwd), "-s", sandbox]

    if skip_git_repo_check:
        cmd.append("--skip-git-repo-check")

    cmd.extend(["--json", "-o", str(response_file)])

    if model:
        cmd.extend(["-m", model])
    if reasoning_effort:
        cmd.extend(["-c", f'model_reasoning_effort="{reasoning_effort}"'])
    if output_schema:
        schema_path = pathlib.Path(output_schema).expanduser().resolve()
        if not schema_path.is_file():
            raise FileNotFoundError(f"输出 schema 文件不存在: {schema_path}")
        cmd.extend(["--output-schema", str(schema_path)])

    for image_item in images:
        image_path = pathlib.Path(image_item).expanduser().resolve()
        if not image_path.is_file():
            raise FileNotFoundError(f"图片文件不存在: {image_path}")
        cmd.extend(["-i", str(image_path)])

    if thread_id:
        cmd.append(thread_id)

    # 通过标准输入读取完整 UTF-8 消息，避免命令行转义损坏
    cmd.append("-")
    return cmd


def default_session_dir(cwd: pathlib.Path) -> pathlib.Path:
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    return cwd / ".codex-bridge" / f"session-{stamp}"


def cmd_check(args: argparse.Namespace) -> int:
    codex_bin = resolve_codex_binary(args.codex_bin)
    completed = subprocess.run(
        [str(codex_bin), "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    sys_name = platform.system().lower()
    payload = {
        "status": "ok",
        "platform": "macos" if sys_name == "darwin" else sys_name,
        "codex_bin": str(codex_bin),
        "version": completed.stdout.strip(),
        "python_version": sys.version.split()[0],
        "claude_dependency": False,
    }
    if not args.exec:
        cwd = normalize_path(args.cwd)
        relay_ok = is_native_relay_available()
        queue_ok = supports_queue(codex_bin)
        app_server_ok = False
        app_server_error = None
        try:
            with HistoryClient(codex_bin, cwd):
                app_server_ok = True
        except Exception as error:
            app_server_error = str(error)

        payload["desktop"] = DESKTOP_APP
        payload["desktop_app_running"] = is_desktop_app_running()
        payload["native_relay_available"] = relay_ok
        payload["native_relay_socket"] = relay_socket_path()
        payload["queue_supported"] = queue_ok
        payload["app_server_ok"] = app_server_ok
        payload["can_create_new_chat_without_ui"] = bool(app_server_ok and (relay_ok or queue_ok))
        if app_server_error:
            payload["app_server_error"] = app_server_error

        requested = args.transport
        ui_bin = find_agent_desktop()
        payload["ui_automation_available"] = bool(ui_bin) and os.name != "nt"

        if requested == "ui":
            payload["desktop_transport"] = "ui"
            payload["desktop_permissions"] = desktop_command("status")["permissions"]
            if payload["desktop_permissions"]["accessibility"]["state"] != "granted":
                raise PermissionError("请为运行 Gemini 的宿主应用授予系统辅助功能权限")
        elif requested == "relay":
            if not relay_ok:
                raise RuntimeError(f"未检测到运行中的 Codex 原生中继（{relay_socket_path()}）")
            if not app_server_ok:
                raise RuntimeError(f"Codex app-server 握手失败：{app_server_error}")
            payload["desktop_transport"] = "relay"
        elif requested == "queue":
            if not queue_ok:
                raise RuntimeError(f"当前 Codex CLI（{codex_bin}）不支持 `codex queue`")
            if not app_server_ok:
                raise RuntimeError(f"Codex app-server 握手失败：{app_server_error}")
            payload["desktop_transport"] = "queue"
        else:
            if relay_ok and app_server_ok:
                payload["desktop_transport"] = "relay"
            elif queue_ok and app_server_ok:
                payload["desktop_transport"] = "queue"
            elif os.name != "nt" and ui_bin:
                payload["desktop_transport"] = "ui"
                payload["desktop_permissions"] = desktop_command("status")["permissions"]
                if payload["desktop_permissions"]["accessibility"]["state"] != "granted":
                    raise PermissionError("请为运行 Gemini 的宿主应用授予系统辅助功能权限")
            else:
                raise RuntimeError(
                    f"原生桌面桥接自检未通过（native_relay_available={relay_ok}, queue_supported={queue_ok}, "
                    f"app_server_ok={app_server_ok}, app_server_error={app_server_error}）"
                )

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_threads(args: argparse.Namespace) -> int:
    codex_bin = resolve_codex_binary(args.codex_bin)
    cwd = normalize_path(args.cwd)
    if not cwd.is_dir():
        raise NotADirectoryError(f"工作目录不存在: {cwd}")
    if args.limit <= 0:
        raise ValueError("--limit 必须大于零")
    threads = list_desktop_threads(codex_bin, cwd, limit=args.limit, all_projects=args.all)
    payload = {
        "status": "ok",
        "cwd": str(cwd),
        "all_projects": bool(args.all),
        "count": len(threads),
        "threads": threads,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_send(args: argparse.Namespace) -> int:
    codex_bin = resolve_codex_binary(args.codex_bin)
    target_cwd = pathlib.Path(args.cwd).expanduser()
    dir_created = False
    if args.create_dir and not target_cwd.exists():
        target_cwd.mkdir(parents=True, exist_ok=True)
        dir_created = True
    cwd = normalize_path(target_cwd)
    if not cwd.is_dir():
        raise NotADirectoryError(f"工作目录不存在: {cwd}（可传入 --create-dir 自动创建）")

    if args.message_file == "-":
        raw_message = sys.stdin.buffer.read()
    else:
        message_path = pathlib.Path(args.message_file).expanduser().resolve()
        if not message_path.is_file():
            raise FileNotFoundError(f"消息文件不存在: {message_path}")
        raw_message = message_path.read_bytes()

    message_text = raw_message.decode("utf-8")
    if not message_text.strip():
        raise ValueError("待发送消息内容为空")
    if args.timeout <= 0:
        raise ValueError("--timeout 必须大于零")

    session_dir = (
        pathlib.Path(args.session_dir).expanduser().resolve()
        if args.session_dir
        else default_session_dir(cwd)
    )
    session_dir.mkdir(parents=True, exist_ok=True)
    with desktop_lock(session_dir / "session.lock"):
        return send_locked(args, codex_bin, cwd, message_text, session_dir, dir_created=dir_created)


def send_locked(args, codex_bin, cwd, message_text, session_dir, dir_created: bool = False) -> int:
    session_file = session_dir / "session.json"
    state = load_session_state(session_file)
    if state.get("cwd") and not same_path(state["cwd"], cwd):
        raise ValueError("此桥接目录已绑定其他项目，请使用该项目对应的 --session-dir")

    backend = "exec" if args.exec else "desktop"

    if args.new_chat and args.thread_id:
        raise ValueError("--new-chat 不能与 --thread-id 同时指定")
    if args.new_chat and state.get("codex_thread_id"):
        raise ValueError("当前 --session-dir 已绑定已有聊天，请使用新的 --session-dir 创建新聊天")

    effective_thread_id = args.thread_id or state.get("codex_thread_id")
    turn_number = len(state["turns"]) + 1
    prefix = f"turn-{turn_number:03d}"

    request_file = session_dir / f"{prefix}-request.md"
    response_file = session_dir / f"{prefix}-response.md"
    events_file = session_dir / f"{prefix}-events.jsonl"
    stderr_file = session_dir / f"{prefix}-stderr.log"

    # 逐字落盘发送内容并计算校验值
    request_bytes = message_text.encode("utf-8")
    request_hash = sha256_bytes(request_bytes)
    if state.get("pending") and state["pending"]["request_sha256"] != request_hash:
        raise ValueError("上一条消息仍待核实，请使用原消息文件续接")
    request_file.write_bytes(request_bytes)

    transport = "exec"
    queue_id = None
    project_id = None
    thread_created = False
    referenced_only = False

    if not args.exec:
        if args.model or args.reasoning_effort or args.image or args.output_schema or args.require_git_repo:
            raise ValueError("桌面模式沿用原聊天设置。请在桌面端选择模型，在交接正文中引用附件与输出要求")
        if state.get("backend") == "desktop" and args.thread_id not in (None, state.get("codex_thread_id")):
            raise ValueError("桥接目录已绑定其他聊天，请为所选聊天创建独立的桥接目录")
        result = send_desktop(
            args, codex_bin, cwd, session_dir, state, request_file, response_file,
            lambda: save_session_state(session_file, state), DEFAULT_SCRATCH_ROOT / "desktop.lock",
        )
        final_thread_id = result["thread_id"]
        codex_turn_id = result["turn_id"]
        transport = result["transport"]
        queue_id = result.get("queue_id")
        project_id = result.get("project_id")
        thread_created = bool(result.get("thread_created", False))
        referenced_only = bool(result.get("referenced_only", False))

        if result["status"] == "queued":
            receipt = {
                "status": "queued",
                "pending": True,
                "session_dir": str(session_dir),
                "session_file": str(session_file),
                "codex_thread_id": final_thread_id,
                "chat_url": thread_url(final_thread_id) if final_thread_id else None,
                "project_id": project_id,
                "dir_created": dir_created,
                "thread_created": thread_created,
                "turn": turn_number,
                "backend": backend,
                "transport": transport,
                "queue_id": queue_id,
                "marker": result.get("marker"),
                "referenced_only": referenced_only,
                "request_file": str(request_file),
                "request_sha256": request_hash,
                "request_bytes": len(request_bytes),
                "desktop_app_running": is_desktop_app_running(),
            }
            print(json.dumps(receipt, ensure_ascii=False, indent=2))
            return 0
    else:
        if args.no_wait:
            raise ValueError("--no-wait 仅支持桌面模式，不支持 --exec")
        if args.new_chat or args.title or args.no_trust:
            raise ValueError("--new-chat、--title 与 --no-trust 仅支持桌面模式，不支持 --exec")
        if state.get("backend") == "desktop" or state.get("pending"):
            raise ValueError("--exec 仅支持非交互会话，请为其使用独立的桥接目录")
        if effective_thread_id:
            with HistoryClient(codex_bin, cwd) as history:
                thread = history.thread(effective_thread_id)
                if thread["source"] != "exec" or not same_path(thread["cwd"], cwd):
                    raise ValueError("--exec 仅支持指定项目中的非交互会话")
        final_thread_id = send_exec(
            args, codex_bin, cwd, effective_thread_id, request_bytes, response_file, events_file, stderr_file,
        )
        codex_turn_id = None

    response_bytes = response_file.read_bytes()
    if not response_bytes.decode("utf-8").strip():
        raise RuntimeError("Codex 生成的回复文件为空")
    response_hash = sha256_bytes(response_bytes)
    turn_record = {
        "turn": turn_number,
        "timestamp": datetime.datetime.now().astimezone().isoformat(),
        "mode": "resume" if effective_thread_id else "new",
        "backend": backend,
        "transport": transport,
        "queue_id": queue_id,
        "project_id": project_id,
        "dir_created": dir_created,
        "thread_created": thread_created,
        "referenced_only": referenced_only if not args.exec else False,
        "sandbox": args.sandbox if args.exec else None,
        "requested_scope": None if args.exec else args.sandbox,
        "model": args.model,
        "reasoning_effort": args.reasoning_effort,
        "codex_turn_id": codex_turn_id,
        "request_file": str(request_file),
        "request_sha256": request_hash,
        "request_bytes": len(request_bytes),
        "response_file": str(response_file),
        "response_sha256": response_hash,
        "response_bytes": len(response_bytes),
        "events_file": str(events_file) if args.exec else None,
        "stderr_file": str(stderr_file) if args.exec else None,
        "exit_code": 0,
    }

    state["codex_thread_id"] = final_thread_id
    state["cwd"] = str(cwd)
    state["backend"] = backend
    state["sandbox"] = args.sandbox if args.exec else None
    if args.model:
        state["model"] = args.model
    state["turns"].append(turn_record)
    save_session_state(session_file, state)

    receipt = {
        "status": "ok",
        "session_dir": str(session_dir),
        "session_file": str(session_file),
        "codex_thread_id": final_thread_id,
        "chat_url": thread_url(final_thread_id) if not args.exec else None,
        **turn_record,
    }
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    return 0


def send_exec(args, codex_bin, cwd, effective_thread_id, request_bytes, response_file, events_file, stderr_file):

    cmd = build_codex_command(
        codex_bin=codex_bin,
        cwd=cwd,
        response_file=response_file,
        sandbox=args.sandbox,
        thread_id=effective_thread_id,
        model=args.model,
        reasoning_effort=args.reasoning_effort,
        images=args.image or [],
        output_schema=args.output_schema,
        skip_git_repo_check=not args.require_git_repo,
    )

    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"

    completed = subprocess.run(
        cmd,
        input=request_bytes,
        capture_output=True,
        cwd=str(cwd),
        env=env,
        timeout=args.timeout,
        check=False,
    )

    stdout_bytes = completed.stdout or b""
    stderr_bytes = completed.stderr or b""
    events_file.write_bytes(stdout_bytes)
    stderr_file.write_bytes(stderr_bytes)

    events_text = stdout_bytes.decode("utf-8", errors="replace")
    parsed_thread_id, event_errors = parse_events_jsonl(events_text)
    final_thread_id = parsed_thread_id or effective_thread_id

    if completed.returncode != 0:
        raise RuntimeError(f"Codex CLI 退出 {completed.returncode}，事件：{event_errors}，日志：{stderr_file}")

    if not response_file.is_file():
        raise FileNotFoundError(
            f"Codex 返回成功但未生成回复文件: {response_file}，请检查事件日志: {events_file}"
        )

    if not final_thread_id:
        raise RuntimeError(f"未找到 Codex CLI 会话 ID，请查看 {events_file}")
    return final_thread_id


def cmd_history(args: argparse.Namespace) -> int:
    codex_bin = resolve_codex_binary(args.codex_bin)
    state = {}
    if args.session_dir:
        session_file = pathlib.Path(args.session_dir).expanduser().resolve() / "session.json"
        if not session_file.is_file():
            raise FileNotFoundError(f"未找到桥接记录：{session_file}")
        state = load_session_state(session_file)
    cwd = normalize_path(args.cwd or state.get("cwd") or os.getcwd())
    thread_id = args.thread_id or state.get("codex_thread_id") or (state.get("pending") or {}).get("thread_id")
    if not thread_id:
        raise ValueError("未找到已绑定的桌面聊天 ID")
    data = read_history(codex_bin, cwd, thread_id, args.after)
    output = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        path = pathlib.Path(args.output).expanduser().resolve()
        path.write_bytes(output.encode("utf-8"))
        print(json.dumps({"thread_id": thread_id, "history_file": str(path), "turn_count": len(data["turns"])}, ensure_ascii=False))
    else:
        print(output, end="")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    session_dir = pathlib.Path(args.session_dir).expanduser().resolve()
    session_file = session_dir / "session.json"
    if not session_file.is_file():
        raise FileNotFoundError(f"未找到会话状态文件: {session_file}")
    state = load_session_state(session_file)
    chat_id = state.get("codex_thread_id") if state.get("backend") == "desktop" else None
    chat_id = (state.get("pending") or {}).get("thread_id") or chat_id
    if chat_id:
        state["chat_url"] = thread_url(chat_id)
    print(json.dumps(state, ensure_ascii=False, indent=2))
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    roots: list[pathlib.Path] = []
    if args.root:
        root_path = normalize_path(args.root)
        roots.append(root_path / ".codex-bridge")
        roots.append(root_path)
    roots.append(DEFAULT_SCRATCH_ROOT)

    seen: set[pathlib.Path] = set()
    sessions: list[dict] = []

    for root in roots:
        if not root.is_dir():
            continue
        for session_file in sorted(root.glob("*/session.json")):
            resolved = session_file.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            state = load_session_state(resolved)
            chat_id = state.get("codex_thread_id") or (state.get("pending") or {}).get("thread_id")
            sessions.append(
                {
                    "session_dir": str(resolved.parent),
                    "codex_thread_id": chat_id,
                    "backend": state.get("backend") or "exec",
                    "chat_url": thread_url(chat_id) if state.get("backend") == "desktop" and chat_id else None,
                    "cwd": state.get("cwd"),
                    "turn_count": len(state.get("turns", [])),
                    "pending": bool(state.get("pending")),
                    "updated_at": state.get("updated_at"),
                }
            )

    print(json.dumps({"sessions": sessions}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codex_bridge.py",
        description="Gemini 与本地 OpenAI Codex 桌面端 / CLI 之间的无损信息互通桥接工具",
    )
    parser.add_argument("--codex-bin", help="手动指定 codex 可执行文件绝对路径")
    subparsers = parser.add_subparsers(dest="command", required=True)

    check_parser = subparsers.add_parser("check", help="检查本地 Codex 原生中继、队列通道、app-server 与版本")
    check_parser.add_argument("--exec", action="store_true", help="只检查非交互 CLI 模式")
    check_parser.add_argument("--cwd", default=os.getcwd(), help="用于测试 app-server 握手的工作目录")
    check_parser.add_argument(
        "--transport",
        choices=["auto", "relay", "queue", "ui"],
        default="auto",
        help="桌面检查模式：auto（默认检测原生中继与官方 codex queue）、relay、queue、ui（仅 macOS agent-desktop）",
    )
    check_parser.set_defaults(func=cmd_check)

    threads_parser = subparsers.add_parser("threads", help="列出 Codex 桌面端中当前项目的可见聊天与 UUID")
    threads_parser.add_argument("--cwd", default=os.getcwd(), help="按项目目录筛选桌面聊天")
    threads_parser.add_argument("--all", action="store_true", help="忽略目录筛选，列出所有项目的近期桌面聊天")
    threads_parser.add_argument("--limit", type=int, default=20, help="最多返回的聊天数量，默认 20")
    threads_parser.set_defaults(func=cmd_threads)

    send_parser = subparsers.add_parser("send", help="经 UTF-8 文件发送消息并落盘完整回复")
    send_parser.add_argument("--exec", action="store_true", help="明确使用独立的非交互 CLI 会话")
    send_parser.add_argument(
        "--transport",
        choices=["auto", "relay", "queue", "ui"],
        default="auto",
        help="桌面投递通道：auto（已有聊天优先 queue，新建聊天优先 relay）、relay、queue、ui（仅 macOS agent-desktop）",
    )
    send_parser.add_argument(
        "--no-wait",
        action="store_true",
        help="桌面模式投递后立即返回 queued 回执，不阻塞等待本轮完成（适合长实验任务）",
    )
    send_parser.add_argument(
        "--open",
        action="store_true",
        help="投递后尝试通过 codex://threads/<id> 唤起对应桌面聊天窗口",
    )
    send_parser.add_argument("--cwd", default=os.getcwd(), help="Codex 运行工作目录")
    send_parser.add_argument(
        "--create-dir",
        action="store_true",
        help="当 --cwd 目录不存在时自动创建该目录，并作为新项目打开可见聊天",
    )
    send_parser.add_argument(
        "--new-chat",
        action="store_true",
        help="在 --cwd 中直接创建新的 Codex 桌面可见聊天（无需预先在界面手动新建）",
    )
    send_parser.add_argument("--title", help="新建桌面聊天时指定的聊天标题")
    send_parser.add_argument(
        "--no-trust",
        action="store_true",
        help="新建桌面聊天时不自动将目录写入 Codex 受信任项目配置",
    )
    send_parser.add_argument("--project-name", help="新建聊天或项目时使用的桌面项目名称，默认使用目录名称")
    send_parser.add_argument("--session-dir", help="会话目录，复用同一目录即可自动续接线程")
    send_parser.add_argument("--thread-id", help="指定需要续接的 Codex 桌面聊天 UUID")
    send_parser.add_argument(
        "--message-file",
        required=True,
        help="包含完整 UTF-8 消息的文件路径，传入 - 表示从标准输入读取",
    )
    send_parser.add_argument(
        "--sandbox",
        choices=["read-only", "workspace-write", "danger-full-access"],
        default="read-only",
        help="桌面模式的请求范围，实际权限由目标聊天管理；--exec 下为沙箱权限",
    )
    send_parser.add_argument("--model", help="可选模型名称覆盖（仅 --exec）")
    send_parser.add_argument("--reasoning-effort", help="可选推理强度覆盖（仅 --exec）")
    send_parser.add_argument(
        "--image",
        action="append",
        help="附加本地图片路径，可重复指定（仅 --exec）",
    )
    send_parser.add_argument("--output-schema", help="可选 JSON Schema 文件路径（仅 --exec）")
    send_parser.add_argument(
        "--require-git-repo",
        action="store_true",
        help="要求目标工作目录必须是 Git 仓库（仅 --exec）",
    )
    send_parser.add_argument(
        "--timeout",
        type=int,
        default=600,
        help="单轮调用超时秒数，默认 600",
    )
    send_parser.set_defaults(func=cmd_send)

    history_parser = subparsers.add_parser("history", help="读取共享桌面聊天中双方可见的消息")
    target = history_parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--session-dir", help="已绑定桌面聊天的桥接目录")
    target.add_argument("--thread-id", help="桌面聊天 ID")
    history_parser.add_argument("--cwd", help="目标聊天所属项目，默认取桥接记录或当前目录")
    history_parser.add_argument("--after", help="只读取指定轮次之后的消息")
    history_parser.add_argument("--output", help="将完整 UTF-8 JSON 写到该路径")
    history_parser.set_defaults(func=cmd_history)

    status_parser = subparsers.add_parser("status", help="查看指定会话的轮次记录与校验值")
    status_parser.add_argument("--session-dir", required=True, help="会话目录路径")
    status_parser.set_defaults(func=cmd_status)

    list_parser = subparsers.add_parser("list", help="列举已有的互通会话目录")
    list_parser.add_argument("--root", help="可选工作区根目录")
    list_parser.set_defaults(func=cmd_list)

    return parser


def main() -> int:
    configure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
