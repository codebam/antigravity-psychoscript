---
name: psychoscript
description: Execute confined, resumable JavaScript programs in the PsychoScript bytecode VM via MCP instead of the builtin terminal tool. Use for shell commands, scripting, workspace file inspection/editing, data transformation, and tool orchestration.
---
# PsychoScript Code Mode

The `psychoscript` plugin replaces the builtin terminal tool (`run_command`, which is blocked by a `PreToolUse` hook) with a confined, resumable JavaScript bytecode VM exposed over MCP.

## MCP Tools

1. `psychoscript_execute(code, timeout_ms=30000)`
   - Compiles strict-mode JavaScript to bytecode and executes it on a stack VM with no ambient `fs`, `process`, timers, `eval`, or network access (max `timeout_ms=600000`).
   - Returns JSON: `{"ok": true, "value": ..., "logs": [...]}` on completion, `{"ok": false, "suspended": true, "snapshot": "<base64>", ...}` if suspended, or `{"ok": false, "error": {"kind": "...", "message": "..."}}` on error.
2. `psychoscript_resume(snapshot, timeout_ms=30000)`
   - Resumes a suspended execution from its build-pinned base64 snapshot (`zlib` + JSON).
3. `psychoscript_search(query, limit=10)`
   - Runs field-weighted BM25 search over the host tools registered inside the PsychoScript VM.

## Inside PsychoScript Scripts

- Supported JS subset: `let`/`const`/`var`, functions & arrow functions, closures, `if`/`else`, `while`, `for`, `for..of`, `for..in`, `break`/`continue`, `try`/`catch`/`finally`, `throw`, template literals, spread, optional chaining `?.`, nullish coalescing `??`, `await`, `console.log`/`warn`/`error`, `Math`, `JSON`, `Object`, `Array`, `String`, `Number`.
- Tool discovery: `search("shell command")` or `tools.search("read file", 5)`.
- Tool invocation:
  - Shell / terminal: `tools.shell.exec({ command: "git status -sb", cwd: "/path/to/repo", timeout_ms: 30000 })`, `tools.shell.exec({ argv: ["git", "diff", "--stat"], cwd })`, or `tools.terminal({ command: "npm test", cwd })`
  - Direct: `tools.fs_read({ path: "README.md" })`
  - Namespaced: `tools.fs.read({ path: "README.md" })`
  - Dynamic: `tools.call("fs_read", { path: "README.md" })`
- JSON string tool outputs are automatically parsed into native JS objects/arrays.

## Example

```javascript
const status = tools.shell.exec({ command: "git status -sb", cwd: "/home/user/repo" });
const files = tools.fs.glob({ pattern: "**/*.py", root: "/home/user/repo", limit: 20 });
console.log(`Exit ${status.exit_code}, found ${files.files.length} Python files`);
return { ok: status.ok, status: status.stdout.trim(), count: files.files.length };
```
