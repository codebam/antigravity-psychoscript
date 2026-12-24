"""Explicit host tools exposed as ``tools.*`` inside the PsychoScript VM.

The PsychoScript VM itself has zero ambient I/O. Every external capability
must be explicitly registered here and is discoverable via BM25 ``search()``.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import os
import re
import shutil
import signal
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

_PLUGIN_ROOT = Path(__file__).resolve().parent.parent


def _is_plugin_or_nix_store(path: Path) -> bool:
    resolved = path.resolve()
    if resolved == _PLUGIN_ROOT or _PLUGIN_ROOT in resolved.parents:
        return True
    return str(resolved).startswith("/nix/store/")


def _workspace_root() -> Path:
    env_root = os.environ.get("PSYCHOSCRIPT_WORKSPACE_ROOT")
    if env_root:
        return Path(os.path.expanduser(env_root)).resolve()
    cwd = Path(os.getcwd()).resolve()
    if not _is_plugin_or_nix_store(cwd):
        return cwd
    pwd = os.environ.get("PWD")
    if pwd:
        pwd_path = Path(pwd).resolve()
        if pwd_path.is_dir() and not _is_plugin_or_nix_store(pwd_path):
            return pwd_path
    return Path.home().resolve()


def _resolve_path(raw_path: str | None) -> Path:
    base = _workspace_root()
    if not raw_path:
        target = base
    else:
        p = Path(os.path.expanduser(str(raw_path)))
        target = p.resolve() if p.is_absolute() else (base / p).resolve()

    confined = os.environ.get("PSYCHOSCRIPT_CONFINED_ROOT")
    if confined:
        confined_root = Path(confined).resolve()
        try:
            target.relative_to(confined_root)
        except ValueError as exc:
            raise PermissionError(
                f"Path '{target}' is outside confined root '{confined_root}'"
            ) from exc
    return target


def _fs_read(args: dict[str, Any]) -> dict[str, Any]:
    path = _resolve_path(args.get("path"))
    if not path.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    max_bytes = int(args.get("max_bytes") or 256_000)
    raw = path.read_bytes()
    truncated = len(raw) > max_bytes
    text = raw[:max_bytes].decode("utf-8", errors="replace")
    lines = text.splitlines()
    total_lines = len(lines)
    start_line = args.get("start_line")
    end_line = args.get("end_line")
    if start_line is not None or end_line is not None:
        s = max(1, int(start_line or 1))
        e = min(total_lines, int(end_line or total_lines))
        content = "\n".join(lines[s - 1 : e])
    else:
        s = 1
        e = total_lines
        content = text
    return {
        "path": str(path),
        "content": content,
        "total_lines": total_lines,
        "start_line": s,
        "end_line": e,
        "truncated": truncated,
    }


def _fs_write(args: dict[str, Any]) -> dict[str, Any]:
    path = _resolve_path(args.get("path"))
    content = str(args.get("content") if args.get("content") is not None else "")
    append = bool(args.get("append", False))
    create_dirs = bool(args.get("create_dirs", True))
    if create_dirs:
        path.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if append else "w"
    with path.open(mode, encoding="utf-8") as fh:
        written = fh.write(content)
    return {"path": str(path), "bytes_written": written, "append": append}


def _fs_list(args: dict[str, Any]) -> dict[str, Any]:
    path = _resolve_path(args.get("path"))
    if not path.is_dir():
        raise NotADirectoryError(f"Not a directory: {path}")
    include_hidden = bool(args.get("include_hidden", False))
    entries: list[dict[str, Any]] = []
    for child in sorted(path.iterdir(), key=lambda p: p.name):
        if not include_hidden and child.name.startswith("."):
            continue
        try:
            st = child.stat()
            size = st.st_size
        except OSError:
            size = 0
        entries.append(
            {
                "name": child.name,
                "path": str(child),
                "type": "dir" if child.is_dir() else "file",
                "size": size,
            }
        )
    return {"path": str(path), "entries": entries, "count": len(entries)}


def _fs_glob(args: dict[str, Any]) -> dict[str, Any]:
    pattern = str(args.get("pattern") or "*")
    root = _resolve_path(args.get("root"))
    limit = max(1, min(int(args.get("limit") or 200), 2000))
    matches: list[str] = []
    for p in sorted(root.glob(pattern)):
        matches.append(str(p))
        if len(matches) >= limit:
            break
    return {"root": str(root), "pattern": pattern, "files": matches, "count": len(matches)}


def _fs_grep(args: dict[str, Any]) -> dict[str, Any]:
    pattern_str = str(args.get("pattern") or "")
    if not pattern_str:
        raise ValueError("pattern is required")
    flags = re.IGNORECASE if args.get("ignore_case") else 0
    regex = re.compile(pattern_str, flags)
    root = _resolve_path(args.get("path"))
    file_glob = str(args.get("glob") or "**/*")
    limit = max(1, min(int(args.get("limit") or 100), 1000))

    targets: list[Path] = [root] if root.is_file() else sorted(root.glob(file_glob))
    hits: list[dict[str, Any]] = []
    for file_path in targets:
        if not file_path.is_file():
            continue
        try:
            if file_path.stat().st_size > 2_000_000:
                continue
            text = file_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for idx, line in enumerate(text.splitlines(), start=1):
            if regex.search(line):
                hits.append({"path": str(file_path), "line": idx, "text": line[:400]})
                if len(hits) >= limit:
                    return {"pattern": pattern_str, "matches": hits, "truncated": True}
    return {"pattern": pattern_str, "matches": hits, "truncated": False}


def _fs_stat(args: dict[str, Any]) -> dict[str, Any]:
    path = _resolve_path(args.get("path"))
    st = path.stat()
    return {
        "path": str(path),
        "exists": True,
        "is_file": path.is_file(),
        "is_dir": path.is_dir(),
        "size": st.st_size,
        "mtime": st.st_mtime,
    }


def _fs_exists(args: dict[str, Any]) -> dict[str, Any]:
    path = _resolve_path(args.get("path"))
    return {"path": str(path), "exists": path.exists()}


def _shell_exec(args: dict[str, Any]) -> dict[str, Any]:
    disabled = str(os.environ.get("PSYCHOSCRIPT_DISABLE_SHELL") or "").strip().lower()
    if disabled in {"1", "true", "yes", "on"}:
        raise PermissionError("Shell execution is disabled by PSYCHOSCRIPT_DISABLE_SHELL")

    argv = args.get("argv")
    if argv is not None:
        if not isinstance(argv, list) or not argv or not all(isinstance(x, str) for x in argv):
            raise ValueError("argv must be a non-empty array of strings")
        cmd: list[str] = list(argv)
    else:
        cmd_str = str(args.get("command") or "").strip()
        if not cmd_str:
            raise ValueError("command or argv is required")
        shell_bin = shutil.which("bash") or "/bin/sh"
        cmd = [shell_bin, "-c", cmd_str]

    cwd = _resolve_path(args.get("cwd"))
    if not cwd.is_dir():
        raise NotADirectoryError(f"Working directory not found: {cwd}")

    run_env = os.environ.copy()
    extra_env = args.get("env")
    if extra_env is not None:
        if not isinstance(extra_env, dict):
            raise ValueError("env must be an object mapping strings to strings or null")
        for k, v in extra_env.items():
            key = str(k)
            if v is None:
                run_env.pop(key, None)
            else:
                run_env[key] = str(v)

    timeout_ms = max(100, min(int(args.get("timeout_ms") or 30_000), 600_000))
    max_bytes = max(1024, min(int(args.get("max_bytes") or 128_000), 2_000_000))
    stdin_arg = args.get("stdin")
    stdin_bytes = None if stdin_arg is None else str(stdin_arg).encode("utf-8")

    started = time.monotonic()
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE if stdin_bytes is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(cwd),
        env=run_env,
        start_new_session=True,
    )

    timed_out = False
    try:
        out_raw, err_raw = proc.communicate(input=stdin_bytes, timeout=timeout_ms / 1000.0)
        returncode = proc.returncode if proc.returncode is not None else 0
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except PermissionError:
            proc.kill()
        try:
            out_raw, err_raw = proc.communicate(timeout=2.0)
        except subprocess.TimeoutExpired:
            out_raw = exc.output if isinstance(exc.output, bytes) else b""
            err_raw = exc.stderr if isinstance(exc.stderr, bytes) else b""
        returncode = proc.returncode if proc.returncode is not None else -signal.SIGKILL

    out_bytes = out_raw or b""
    err_bytes = err_raw or b""
    stdout_truncated = len(out_bytes) > max_bytes
    stderr_truncated = len(err_bytes) > max_bytes
    return {
        "ok": (returncode == 0) and (not timed_out),
        "exit_code": int(returncode),
        "stdout": out_bytes[:max_bytes].decode("utf-8", errors="replace"),
        "stderr": err_bytes[:max_bytes].decode("utf-8", errors="replace"),
        "stdout_truncated": stdout_truncated,
        "stderr_truncated": stderr_truncated,
        "timed_out": timed_out,
        "cwd": str(cwd),
        "duration_ms": int((time.monotonic() - started) * 1000),
    }


def _env_cwd(_args: dict[str, Any]) -> dict[str, Any]:
    return {"cwd": str(_workspace_root())}


def _env_now(_args: dict[str, Any]) -> dict[str, Any]:
    now = datetime.datetime.now(datetime.timezone.utc)
    return {"iso": now.isoformat(), "epoch_ms": int(now.timestamp() * 1000)}


def _text_hash(args: dict[str, Any]) -> dict[str, Any]:
    text = str(args.get("text") or "")
    algo = str(args.get("algorithm") or "sha256").lower()
    if algo not in {"sha256", "sha1", "md5", "sha512"}:
        raise ValueError(f"Unsupported hash algorithm: {algo}")
    digest = hashlib.new(algo, text.encode("utf-8")).hexdigest()
    return {"algorithm": algo, "digest": digest}


def _text_base64_encode(args: dict[str, Any]) -> dict[str, Any]:
    text = str(args.get("text") or "")
    return {"encoded": base64.b64encode(text.encode("utf-8")).decode("ascii")}


def _text_base64_decode(args: dict[str, Any]) -> dict[str, Any]:
    encoded = str(args.get("encoded") or "")
    return {"text": base64.b64decode(encoded.encode("ascii")).decode("utf-8", errors="replace")}


_SHELL_PARAMETERS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "command": {"type": "string", "description": "Shell command string executed with bash -c."},
        "argv": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Direct process argument list executed without shell interpolation.",
        },
        "cwd": {"type": "string", "description": "Working directory (defaults to workspace root)."},
        "env": {
            "type": "object",
            "description": "Extra environment variables merged into the subprocess environment (null unsets).",
        },
        "stdin": {"type": "string", "description": "Optional UTF-8 string passed to standard input."},
        "timeout_ms": {
            "type": "integer",
            "description": "Command timeout in milliseconds (default 30000, max 600000).",
        },
        "max_bytes": {
            "type": "integer",
            "description": "Maximum bytes returned per stream for stdout and stderr (default 128000).",
        },
    },
}


HOST_TOOLS: list[tuple[dict[str, Any], Callable[[dict[str, Any]], Any]]] = [
    (
        {
            "name": "shell_exec",
            "namespace": "shell",
            "leaf": "exec",
            "description": "Run a shell command or argv subprocess and return structured exit_code, stdout, stderr, and duration_ms.",
            "parameters": _SHELL_PARAMETERS,
        },
        _shell_exec,
    ),
    (
        {
            "name": "terminal",
            "namespace": "",
            "leaf": "",
            "description": "Run a terminal shell command or argv subprocess (alias for shell_exec).",
            "parameters": _SHELL_PARAMETERS,
        },
        _shell_exec,
    ),
    (
        {
            "name": "fs_read",
            "namespace": "fs",
            "leaf": "read",
            "description": "Read a UTF-8 text file, optionally sliced by 1-based start_line and end_line.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path (absolute or relative to workspace)."},
                    "start_line": {"type": "integer", "description": "1-based inclusive start line."},
                    "end_line": {"type": "integer", "description": "1-based inclusive end line."},
                    "max_bytes": {"type": "integer", "description": "Maximum bytes to read (default 256000)."},
                },
                "required": ["path"],
            },
        },
        _fs_read,
    ),
    (
        {
            "name": "fs_write",
            "namespace": "fs",
            "leaf": "write",
            "description": "Write or append UTF-8 text content to a file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Destination file path."},
                    "content": {"type": "string", "description": "Text content to write."},
                    "append": {"type": "boolean", "description": "Append instead of overwrite (default false)."},
                    "create_dirs": {"type": "boolean", "description": "Create parent directories (default true)."},
                },
                "required": ["path", "content"],
            },
        },
        _fs_write,
    ),
    (
        {
            "name": "fs_list",
            "namespace": "fs",
            "leaf": "list",
            "description": "List files and directories inside a folder with sizes and types.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Directory path (defaults to workspace root)."},
                    "include_hidden": {"type": "boolean", "description": "Include dotfiles (default false)."},
                },
            },
        },
        _fs_list,
    ),
    (
        {
            "name": "fs_glob",
            "namespace": "fs",
            "leaf": "glob",
            "description": "Find files matching a glob pattern under a root directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Glob pattern such as '**/*.py'."},
                    "root": {"type": "string", "description": "Root directory (defaults to workspace root)."},
                    "limit": {"type": "integer", "description": "Maximum matches to return (default 200)."},
                },
                "required": ["pattern"],
            },
        },
        _fs_glob,
    ),
    (
        {
            "name": "fs_grep",
            "namespace": "fs",
            "leaf": "grep",
            "description": "Search files for lines matching a regular expression.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Regular expression pattern."},
                    "path": {"type": "string", "description": "File or directory to search (defaults to workspace)."},
                    "glob": {"type": "string", "description": "Glob filter when searching a directory (default '**/*')."},
                    "ignore_case": {"type": "boolean", "description": "Case-insensitive search (default false)."},
                    "limit": {"type": "integer", "description": "Maximum matching lines (default 100)."},
                },
                "required": ["pattern"],
            },
        },
        _fs_grep,
    ),
    (
        {
            "name": "fs_stat",
            "namespace": "fs",
            "leaf": "stat",
            "description": "Return metadata (type, size, mtime) for a file or directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to inspect."},
                },
                "required": ["path"],
            },
        },
        _fs_stat,
    ),
    (
        {
            "name": "fs_exists",
            "namespace": "fs",
            "leaf": "exists",
            "description": "Check whether a file or directory exists.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to check."},
                },
                "required": ["path"],
            },
        },
        _fs_exists,
    ),
    (
        {
            "name": "env_cwd",
            "namespace": "env",
            "leaf": "cwd",
            "description": "Return the current workspace working directory.",
            "parameters": {"type": "object", "properties": {}},
        },
        _env_cwd,
    ),
    (
        {
            "name": "env_now",
            "namespace": "env",
            "leaf": "now",
            "description": "Return the current UTC timestamp in ISO-8601 format and epoch milliseconds.",
            "parameters": {"type": "object", "properties": {}},
        },
        _env_now,
    ),
    (
        {
            "name": "text_hash",
            "namespace": "text",
            "leaf": "hash",
            "description": "Compute a cryptographic hash (sha256, sha512, sha1, md5) of a UTF-8 string.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Input string to hash."},
                    "algorithm": {"type": "string", "description": "Hash algorithm (default sha256)."},
                },
                "required": ["text"],
            },
        },
        _text_hash,
    ),
    (
        {
            "name": "text_base64_encode",
            "namespace": "text",
            "leaf": "base64_encode",
            "description": "Base64-encode a UTF-8 string.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "UTF-8 string to encode."},
                },
                "required": ["text"],
            },
        },
        _text_base64_encode,
    ),
    (
        {
            "name": "text_base64_decode",
            "namespace": "text",
            "leaf": "base64_decode",
            "description": "Decode a base64 string into UTF-8 text.",
            "parameters": {
                "type": "object",
                "properties": {
                    "encoded": {"type": "string", "description": "Base64-encoded string."},
                },
                "required": ["encoded"],
            },
        },
        _text_base64_decode,
    ),
]
