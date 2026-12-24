# PsychoScript for Antigravity

A confined, resumable JavaScript bytecode VM (**PsychoScript**) plugin for Google Antigravity, ported from [codebam/hermes-psychoscript](https://github.com/codebam/hermes-psychoscript) and inspired by [Code Mode](https://anoma.ly/notes/codemode/) and [anomalyco/psychoscript](https://github.com/anomalyco/psychoscript).

Pure Python, zero external dependencies.

## What It Includes

- **MCP Server (`mcp_config.json` + `src/mcp_server.py`)** — Pure-Python stdio JSON-RPC 2.0 MCP server exposing:
  - `psychoscript_execute(code, timeout_ms=30000)` — Compile and run strict-mode JS on a confined stack VM with access to `tools.*`, `tools.<namespace>.<name>({...})`, `tools.call(name, args)`, and `search(query)` (up to `timeout_ms=600000`).
  - `psychoscript_resume(snapshot, timeout_ms=30000)` — Resume a suspended run from its build-pinned base64 snapshot (`zlib` + JSON).
  - `psychoscript_search(query, limit=10)` — Field-weighted BM25 search over the PsychoScript host tool catalog.
- **Terminal Blocker Hook (`hooks.json` + `hooks/block_terminal.sh`)** — `PreToolUse` lifecycle hook matching `run_command` that returns `{"decision": "deny", ...}` to disable the builtin terminal tool.
- **Always-On Rule (`rules/AGENTS.md`)** — Instructs the agent not to call `run_command` and to use the `psychoscript_*` MCP tools instead.
- **Skill (`skills/psychoscript/SKILL.md`)** — Usage guide for PsychoScript Code Mode, `tools.*`, `search()`, and snapshot resume.

## Built-in Host Tools (`tools.*`)

Because Antigravity MCP servers run out-of-process, external capabilities are registered explicitly in `src/host_tools.py` (the VM itself has zero ambient `fs`, `process`, timers, `eval`, or network access):

- `shell.exec` / `shell_exec` / `terminal` — Run a shell command (`command`) or direct process (`argv`) with optional `cwd`, `env`, `stdin`, `timeout_ms`, and `max_bytes`, returning `{ ok, exit_code, stdout, stderr, stdout_truncated, stderr_truncated, timed_out, cwd, duration_ms }` (set `PSYCHOSCRIPT_DISABLE_SHELL=1` to opt out)
- `fs.read` / `fs_read` — Read UTF-8 files (with optional line slicing)
- `fs.write` / `fs_write` — Write or append UTF-8 files
- `fs.list` / `fs_list` — List directory entries
- `fs.glob` / `fs_glob` — Glob files under a root directory
- `fs.grep` / `fs_grep` — Regex search across files
- `fs.stat` / `fs_stat` — File/directory metadata
- `fs.exists` / `fs_exists` — Path existence check
- `env.cwd` / `env_cwd` — Current workspace root (skips `/nix/store/` and the plugin dir when launched from a store symlink)
- `env.now` / `env_now` — Current UTC ISO-8601 timestamp and epoch ms
- `text.hash` / `text_hash` — Cryptographic hash (`sha256`, `sha512`, `sha1`, `md5`)
- `text.base64_encode` / `text_base64_decode` — Base64 encoding/decoding

## Installation

### Local / Workspace Plugin
Clone or copy this repository into `.agents/plugins/psychoscript/` (project-scoped) or `~/.gemini/config/plugins/psychoscript/` (global):

```bash
git clone https://github.com/codebam/antigravity-psychoscript ~/.gemini/config/plugins/psychoscript
```

### Remote Sessions Persistence
To persist across remote Antigravity sessions, install it from `/home/antigravity/env-setup.sh` (project-scoped) or `.agents/environment.json` (repo-scoped):

```bash
mkdir -p /home/antigravity/.agents/plugins /home/antigravity/.gemini/config/plugins
if [ ! -d /home/antigravity/.agents/plugins/psychoscript ]; then
  git clone --depth=1 https://github.com/codebam/antigravity-psychoscript /home/antigravity/.agents/plugins/psychoscript
fi
chmod +x /home/antigravity/.agents/plugins/psychoscript/hooks/block_terminal.sh \
         /home/antigravity/.agents/plugins/psychoscript/src/mcp_server.py
ln -sfn /home/antigravity/.agents/plugins/psychoscript /home/antigravity/.gemini/config/plugins/psychoscript
```

## Testing

```bash
python3 src/test_plugin.py -v
```
