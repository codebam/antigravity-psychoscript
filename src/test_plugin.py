"""End-to-end tests for the Antigravity PsychoScript plugin."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent
PLUGIN_DIR = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from mcp_server import handle_execute, handle_search  # noqa: E402


class TestAntigravityPsychoScriptPlugin(unittest.TestCase):
    def test_mcp_stdio_roundtrip(self) -> None:
        requests = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test"}},
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "psychoscript_search", "arguments": {"query": "read file", "limit": 3}},
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "psychoscript_execute",
                    "arguments": {
                        "code": """
                            const hits = search("hash");
                            const digest = tools.text.hash({ text: "psychoscript" });
                            console.log("top:", hits[0].name);
                            return { top: hits[0].name, algo: digest.algorithm, len: digest.digest.length };
                        """
                    },
                },
            },
        ]
        stdin_payload = "\n".join(json.dumps(r) for r in requests) + "\n"
        proc = subprocess.run(
            [sys.executable, str(SRC_DIR / "mcp_server.py")],
            input=stdin_payload,
            text=True,
            capture_output=True,
            check=True,
            timeout=15,
        )
        lines = [json.loads(line) for line in proc.stdout.strip().splitlines() if line.strip()]
        self.assertEqual(len(lines), 4)

        # initialize
        self.assertEqual(lines[0]["id"], 1)
        self.assertEqual(lines[0]["result"]["serverInfo"]["name"], "psychoscript")

        # tools/list
        tool_names = [t["name"] for t in lines[1]["result"]["tools"]]
        self.assertEqual(tool_names, ["psychoscript_execute", "psychoscript_resume", "psychoscript_search"])

        # psychoscript_search
        search_payload = json.loads(lines[2]["result"]["content"][0]["text"])
        self.assertEqual(search_payload["results"][0]["name"], "fs_read")

        # psychoscript_execute
        exec_payload = json.loads(lines[3]["result"]["content"][0]["text"])
        self.assertTrue(exec_payload["ok"], exec_payload)
        self.assertEqual(exec_payload["value"], {"top": "text_hash", "algo": "sha256", "len": 64})

    def test_fs_host_tools_in_vm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code = f"""
                const target = "{tmp}/hello.txt";
                tools.fs.write({{ path: target, content: "line1\\nhello world\\nline3\\n" }});
                const read = tools.fs.read({{ path: target, start_line: 2, end_line: 2 }});
                const grep = tools.fs.grep({{ path: "{tmp}", pattern: "hello" }});
                return {{ line: read.content, matches: grep.matches.length }};
            """
            res = json.loads(handle_execute({"code": code}))
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["value"], {"line": "hello world", "matches": 1})

    def test_pre_tool_use_hook_blocks_run_command(self) -> None:
        hook_input = json.dumps(
            {
                "conversationId": "test-conv",
                "hookEventName": "PreToolUse",
                "toolCall": {"id": "toolu_1", "name": "run_command", "args": {"CommandLine": "echo hi"}},
            }
        )
        proc = subprocess.run(
            ["./hooks/block_terminal.sh"],
            cwd=str(PLUGIN_DIR),
            input=hook_input,
            text=True,
            capture_output=True,
            check=True,
            timeout=5,
        )
        out = json.loads(proc.stdout.strip())
        self.assertEqual(out["decision"], "deny")
        self.assertIn("psychoscript_execute", out["reason"])

    def test_plugin_json_and_hooks_json_valid(self) -> None:
        plugin_meta = json.loads((PLUGIN_DIR / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(plugin_meta["name"], "psychoscript")
        hooks_cfg = json.loads((PLUGIN_DIR / "hooks.json").read_text(encoding="utf-8"))
        pre = hooks_cfg["psychoscript-disable-terminal"]["PreToolUse"][0]
        self.assertEqual(pre["matcher"], "run_command")
        mcp_cfg = json.loads((PLUGIN_DIR / "mcp_config.json").read_text(encoding="utf-8"))
        self.assertIn("psychoscript", mcp_cfg["mcpServers"])


if __name__ == "__main__":
    unittest.main()
