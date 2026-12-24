---
name: psychoscript
description: Execute confined, resumable JavaScript programs in the PsychoScript bytecode VM via MCP instead of the builtin terminal tool. Use for scripting, workspace file inspection/editing, data transformation, and tool orchestration.
---
# PsychoScript Code Mode

The `psychoscript` plugin replaces the builtin terminal tool (`run_command`, which is blocked by a `PreToolUse` hook) with a confined, resumable JavaScript bytecode VM exposed over MCP.

## MCP Tools

1. `psychoscript_execute(code, timeout_ms=30000)`
   - Compiles strict-mode JavaScript to bytecode and executes it on a stack VM with no ambient `fs`, `process`, timers, `eval`, or network access.
   - Returns JSON: `{"ok": true, "value": ..., "logs": [...]}` on completion, `{"ok": false, "suspended": true, "snapshot": "<base64>", ...}` if suspended, or `{"ok": false, "error": {"kind": "...", "message": "..."}}` on error.
2. `psychoscript_resume(snapshot, timeout_ms=30000)`
   - Resumes a suspended execution from its build-pinned base64 snapshot (`zlib` + JSON).
3. `psychoscript_search(query, limit=10)`
   - Runs field-weighted BM25 search over the host tools registered inside the PsychoScript VM.

## Inside PsychoScript Scripts

- Supported JS subset: `let`/`const`/`var`, functions & arrow functions, closures, `if`/`else`, `while`, `for`, `for..of`, `for..in`, `break`/`continue`, `try`/`catch`/`finally`, `throw`, template literals, spread, optional chaining `?.`, nullish coalescing `??`, `await`, `console.log`/`warn`/`error`, `Math`, `JSON`, `Object`, `Array`, `String`, `Number`.
- Tool discovery: `search("grep files")` or `tools.search("read file", 5)`.
- Tool invocation:
  - Direct: `tools.fs_read({ path: "README.md" })`
  - Namespaced: `tools.fs.read({ path: "README.md" })`
  - Dynamic: `tools.call("fs_read", { path: "README.md" })`
- JSON string tool outputs are automatically parsed into native JS objects/arrays.

## Example

```javascript
const files = tools.fs.glob({ pattern: "**/*.py", limit: 20 });
const matches = tools.fs.grep({ pattern: "def main", glob: "*.py" });
console.log(`Found ${files.files.length} Python files`);
return { files: files.files, matches: matches.matches };
```
