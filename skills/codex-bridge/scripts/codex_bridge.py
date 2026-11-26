import argparse
import datetime
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys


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
    session_file.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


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
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    if (cwd / ".git").exists():
        return cwd / ".codex-bridge" / f"session-{stamp}"
    return DEFAULT_SCRATCH_ROOT / f"session-{stamp}"


def cmd_check(args: argparse.Namespace) -> int:
    codex_bin = resolve_codex_binary(args.codex_bin)
    completed = subprocess.run(
        [str(codex_bin), "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    payload = {
        "status": "ok",
        "codex_bin": str(codex_bin),
        "version": completed.stdout.strip(),
        "python_version": sys.version.split()[0],
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_send(args: argparse.Namespace) -> int:
    codex_bin = resolve_codex_binary(args.codex_bin)
    cwd = pathlib.Path(args.cwd).expanduser().resolve()
    if not cwd.is_dir():
        raise NotADirectoryError(f"工作目录不存在: {cwd}")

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

    session_dir = (
        pathlib.Path(args.session_dir).expanduser().resolve()
        if args.session_dir
        else default_session_dir(cwd)
    )
    session_dir.mkdir(parents=True, exist_ok=True)
    session_file = session_dir / "session.json"
    state = load_session_state(session_file)

    effective_thread_id = args.thread_id or state.get("codex_thread_id")
    turn_number = len(state["turns"]) + 1
    prefix = f"turn-{turn_number:03d}"

    request_file = session_dir / f"{prefix}-request.md"
    response_file = session_dir / f"{prefix}-response.md"
    events_file = session_dir / f"{prefix}-events.jsonl"
    stderr_file = session_dir / f"{prefix}-stderr.log"

    # 逐字落盘发送内容并计算校验值
    request_bytes = message_text.encode("utf-8")
    request_file.write_bytes(request_bytes)
    request_hash = sha256_bytes(request_bytes)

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
        failure = {
            "status": "error",
            "exit_code": completed.returncode,
            "session_dir": str(session_dir),
            "codex_thread_id": final_thread_id,
            "turn": turn_number,
            "request_file": str(request_file),
            "events_file": str(events_file),
            "stderr_file": str(stderr_file),
            "event_errors": event_errors,
            "stderr_tail": stderr_bytes.decode("utf-8", errors="replace")[-2000:],
        }
        print(json.dumps(failure, ensure_ascii=False, indent=2), file=sys.stderr)
        return completed.returncode

    if not response_file.is_file():
        raise FileNotFoundError(
            f"Codex 返回成功但未生成回复文件: {response_file}，请检查事件日志: {events_file}"
        )

    response_bytes = response_file.read_bytes()
    response_text = response_bytes.decode("utf-8")
    if not response_text.strip():
        raise RuntimeError(
            f"Codex 生成的回复文件为空: {response_file}，请检查事件日志: {events_file}"
        )
    response_hash = sha256_bytes(response_bytes)

    turn_record = {
        "turn": turn_number,
        "timestamp": datetime.datetime.now().astimezone().isoformat(),
        "mode": "resume" if effective_thread_id else "new",
        "sandbox": args.sandbox,
        "model": args.model,
        "reasoning_effort": args.reasoning_effort,
        "request_file": str(request_file),
        "request_sha256": request_hash,
        "request_bytes": len(request_bytes),
        "response_file": str(response_file),
        "response_sha256": response_hash,
        "response_bytes": len(response_bytes),
        "events_file": str(events_file),
        "stderr_file": str(stderr_file),
        "exit_code": completed.returncode,
    }

    state["codex_thread_id"] = final_thread_id
    state["cwd"] = str(cwd)
    state["sandbox"] = args.sandbox
    if args.model:
        state["model"] = args.model
    state["turns"].append(turn_record)
    save_session_state(session_file, state)

    receipt = {
        "status": "ok",
        "session_dir": str(session_dir),
        "session_file": str(session_file),
        "codex_thread_id": final_thread_id,
        "turn": turn_number,
        "mode": turn_record["mode"],
        "request_file": str(request_file),
        "request_sha256": request_hash,
        "request_bytes": len(request_bytes),
        "response_file": str(response_file),
        "response_sha256": response_hash,
        "response_bytes": len(response_bytes),
        "events_file": str(events_file),
    }
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    session_dir = pathlib.Path(args.session_dir).expanduser().resolve()
    session_file = session_dir / "session.json"
    if not session_file.is_file():
        raise FileNotFoundError(f"未找到会话状态文件: {session_file}")
    state = load_session_state(session_file)
    print(json.dumps(state, ensure_ascii=False, indent=2))
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    roots: list[pathlib.Path] = []
    if args.root:
        root_path = pathlib.Path(args.root).expanduser().resolve()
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
            sessions.append(
                {
                    "session_dir": str(resolved.parent),
                    "codex_thread_id": state.get("codex_thread_id"),
                    "cwd": state.get("cwd"),
                    "turn_count": len(state.get("turns", [])),
                    "updated_at": state.get("updated_at"),
                }
            )

    print(json.dumps({"sessions": sessions}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codex_bridge.py",
        description="Gemini 与本地 OpenAI Codex CLI 之间的无损信息互通桥接工具",
    )
    parser.add_argument("--codex-bin", help="手动指定 codex.exe 绝对路径")
    subparsers = parser.add_subparsers(dest="command", required=True)

    check_parser = subparsers.add_parser("check", help="检查本地 codex 可执行文件与版本")
    check_parser.set_defaults(func=cmd_check)

    send_parser = subparsers.add_parser("send", help="经 UTF-8 文件发送消息并落盘完整回复")
    send_parser.add_argument("--cwd", default=os.getcwd(), help="Codex 运行工作目录")
    send_parser.add_argument("--session-dir", help="会话目录，复用同一目录即可自动续接线程")
    send_parser.add_argument("--thread-id", help="手动指定需要续接的 Codex 线程 UUID")
    send_parser.add_argument(
        "--message-file",
        required=True,
        help="包含完整 UTF-8 消息的文件路径，传入 - 表示从标准输入读取",
    )
    send_parser.add_argument(
        "--sandbox",
        choices=["read-only", "workspace-write", "danger-full-access"],
        default="read-only",
        help="Codex 执行沙箱权限，默认 read-only",
    )
    send_parser.add_argument("--model", help="可选模型名称覆盖")
    send_parser.add_argument("--reasoning-effort", help="可选推理强度覆盖")
    send_parser.add_argument(
        "--image",
        action="append",
        help="附加本地图片路径，可重复指定",
    )
    send_parser.add_argument("--output-schema", help="可选 JSON Schema 文件路径")
    send_parser.add_argument(
        "--require-git-repo",
        action="store_true",
        help="要求目标工作目录必须是 Git 仓库",
    )
    send_parser.add_argument(
        "--timeout",
        type=int,
        default=600,
        help="单轮调用超时秒数，默认 600",
    )
    send_parser.set_defaults(func=cmd_send)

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
