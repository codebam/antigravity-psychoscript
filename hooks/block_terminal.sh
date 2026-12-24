#!/usr/bin/env bash
set -euo pipefail

# Drain stdin so the host never sees a broken pipe.
cat >/dev/null || true

printf '%s\n' '{"decision":"deny","reason":"The builtin terminal tool (run_command) is disabled by the psychoscript plugin. Use psychoscript_execute with tools.shell.exec({ command, cwd }) or tools.terminal({ command, cwd }) instead."}'
