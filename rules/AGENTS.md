# PsychoScript Code Mode

The builtin terminal tool (`run_command`) is **disabled** by the `psychoscript` plugin (`PreToolUse` hook denies all `run_command` calls).

## Required Workflow

- **Do not call `run_command`.** Use the `psychoscript` MCP tools instead for shell execution, scripting, data processing, file exploration, and multi-step automation:
  - `psychoscript_execute(code, timeout_ms=30000)` — Compile and run a strict-mode JavaScript program inside the confined, resumable PsychoScript bytecode VM (up to `timeout_ms=600000`).
  - `psychoscript_search(query, limit=10)` — Search the available PsychoScript host tool catalog (`tools.*`) using field-weighted BM25.
  - `psychoscript_resume(snapshot, timeout_ms=30000)` — Resume a suspended PsychoScript run from its base64 snapshot.
- Run shell commands inside `psychoscript_execute` via `tools.shell.exec({ command, cwd, env, stdin, timeout_ms })`, `tools.shell.exec({ argv: [...], cwd })`, or `tools.terminal({ command, cwd })`.
- Discover all host tools with `search(query)` or `tools.search(query)` and invoke them via `tools.<name>({...})`, `tools.<namespace>.<name>({...})`, or `tools.call(name, args)`.
- Keep scripts self-contained and return structured JSON values; `console.log`/`warn`/`error` output is captured in the `logs` array of the result.
