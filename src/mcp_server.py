#!/usr/bin/env python3
"""Zero-dependency Stdio MCP server for the Antigravity PsychoScript plugin.

Exposes three MCP tools backed by the confined, resumable PsychoScript JS VM:
- ``psychoscript_execute``: compile & run a JS script against host tools
- ``psychoscript_resume``: resume a suspended PsychoScript snapshot
- ``psychoscript_search``: field-weighted BM25 search over the host tool catalog
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from host_tools import HOST_TOOLS  # noqa: E402
from search import ToolSearchIndex  # noqa: E402
from vm import HostFn, Limits, Runtime  # noqa: E402

SERVER_NAME = "psychoscript"
SERVER_VERSION = "0.2.0"
DEFAULT_PROTOCOL_VERSION = "2024-11-05"

_BLOCKED_SELF_TOOLS = frozenset({"psychoscript_execute", "psychoscript_resume"})

_TOOL_HANDLERS = {meta["name"]: fn for meta, fn in HOST_TOOLS}
_TOOL_CATALOG = [
    {
        "name": meta["name"],
        "namespace": meta.get("namespace", ""),
        "description": meta.get("description", ""),
        "parameters": meta.get("parameters", {}),
    }
    for meta, _ in HOST_TOOLS
]


def _call_host_tool(tool_name: str, args: dict[str, Any]) -> Any:
    if tool_name in _BLOCKED_SELF_TOOLS:
        raise RuntimeError(f"Recursive call to {tool_name} is not allowed inside PsychoScript")
    handler = _TOOL_HANDLERS.get(tool_name)
    if handler is None:
        raise RuntimeError(f"Unknown PsychoScript host tool: {tool_name}")
    raw = handler(args or {})
    if isinstance(raw, str):
        s = raw.strip()
        if (s.startswith("{") and s.endswith("}")) or (s.startswith("[") and s.endswith("]")):
            try:
                return json.loads(s)
            except json.JSONDecodeError:
                return raw
    return raw


def _build_runtime(timeout_ms: int = 30_000, max_output_bytes: int = 256_000) -> Runtime:
    index = ToolSearchIndex(_TOOL_CATALOG)

    def _search(query: str, limit: int = 10) -> list[dict[str, Any]]:
        return index.search(str(query), limit=int(limit))

    tools_ns: dict[str, Any] = {
        "search": HostFn(fn=_search, name="tools.search", idempotent=True),
        "call": HostFn(
            fn=lambda name, args=None: _call_host_tool(str(name), args if isinstance(args, dict) else {}),
            name="tools.call",
        ),
    }

    for meta, _ in HOST_TOOLS:
        tname = meta["name"]
        if tname in _BLOCKED_SELF_TOOLS:
            continue

        def _make_wrapper(bound_name: str) -> HostFn:
            def _wrapper(args: Any = None) -> Any:
                return _call_host_tool(bound_name, args if isinstance(args, dict) else {})

            return HostFn(fn=_wrapper, name=f"tools.{bound_name}")

        wrapper = _make_wrapper(tname)
        tools_ns[tname] = wrapper

        ns = meta.get("namespace")
        leaf = meta.get("leaf")
        if ns and leaf:
            bucket = tools_ns.setdefault(ns, {})
            if isinstance(bucket, dict):
                bucket[leaf] = wrapper

    return Runtime(
        globals_map={
            "search": HostFn(fn=_search, name="search", idempotent=True),
            "tools": tools_ns,
        },
        limits=Limits(
            timeout_ms=max(100, min(timeout_ms, 600_000)),
            max_output_bytes=max_output_bytes,
        ),
    )


def handle_execute(args: dict[str, Any]) -> str:
    code = str(args.get("code") or "")
    if not code.strip():
        return json.dumps({"ok": False, "error": {"kind": "ValueError", "message": "code is required"}})
    timeout_ms = int(args.get("timeout_ms") or 30_000)
    runtime = _build_runtime(timeout_ms=timeout_ms)
    try:
        result = runtime.execute(code)
    except Exception as exc:
        result = {"ok": False, "error": {"kind": type(exc).__name__, "message": str(exc)}}
    return json.dumps(result)


def handle_resume(args: dict[str, Any]) -> str:
    snapshot = str(args.get("snapshot") or "").strip()
    if not snapshot:
        return json.dumps({"ok": False, "error": {"kind": "ValueError", "message": "snapshot is required"}})
    timeout_ms = int(args.get("timeout_ms") or 30_000)
    runtime = _build_runtime(timeout_ms=timeout_ms)
    try:
        result = runtime.resume(snapshot).run()
    except Exception as exc:
        result = {"ok": False, "error": {"kind": type(exc).__name__, "message": str(exc)}}
    return json.dumps(result)


def handle_search(args: dict[str, Any]) -> str:
    query = str(args.get("query") or "")
    limit = int(args.get("limit") or 10)
    index = ToolSearchIndex(_TOOL_CATALOG)
    return json.dumps({"query": query, "results": index.search(query, limit=limit)})


MCP_TOOLS = [
    {
        "name": "psychoscript_execute",
        "description": (
            "Execute a strict-mode JavaScript program inside a confined, resumable PsychoScript "
            "bytecode VM. Use this instead of the disabled builtin terminal tool. Run shell commands "
            "via tools.shell.exec({ command, cwd, timeout_ms }) or tools.terminal({ command, cwd }), "
            "call other registered host tools via tools.<name>({...}), tools.<namespace>.<name>({...}), "
            "or tools.call(name, args), and discover tools lazily with search(query)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "JavaScript program to compile to bytecode and execute.",
                },
                "timeout_ms": {
                    "type": "integer",
                    "description": "Execution timeout in milliseconds (default 30000, max 600000).",
                    "default": 30000,
                },
            },
            "required": ["code"],
        },
    },
    {
        "name": "psychoscript_resume",
        "description": "Resume a suspended PsychoScript execution from its base64 snapshot.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "snapshot": {
                    "type": "string",
                    "description": "Base64-encoded build-pinned snapshot returned by a suspended run.",
                },
                "timeout_ms": {
                    "type": "integer",
                    "description": "Execution timeout in milliseconds (default 30000, max 600000).",
                    "default": 30000,
                },
            },
            "required": ["snapshot"],
        },
    },
    {
        "name": "psychoscript_search",
        "description": "Field-weighted BM25 search over the PsychoScript host tool catalog for Code Mode discovery.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query (verbs, tool names, domains)."},
                "limit": {"type": "integer", "description": "Maximum results to return.", "default": 10},
            },
            "required": ["query"],
        },
    },
]


def _write_message(msg: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def _handle_request(req: dict[str, Any]) -> dict[str, Any] | None:
    req_id = req.get("id")
    method = req.get("method")
    params = req.get("params") or {}

    # JSON-RPC notifications have no id and expect no response.
    if req_id is None:
        return None

    if method == "initialize":
        proto = params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": proto,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}

    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            arguments = {}
        try:
            if name == "psychoscript_execute":
                text = handle_execute(arguments)
            elif name == "psychoscript_resume":
                text = handle_resume(arguments)
            elif name == "psychoscript_search":
                text = handle_search(arguments)
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": f"Unknown tool: {name}"},
                }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": text}],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(
                                {"ok": False, "error": {"kind": type(exc).__name__, "message": str(exc)}}
                            ),
                        }
                    ],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            _write_message(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
            )
            continue
        if not isinstance(req, dict):
            continue
        resp = _handle_request(req)
        if resp is not None:
            _write_message(resp)


if __name__ == "__main__":
    main()
