## Filesystem Confinement Policy

A PreToolUse hook is active on ALL Bash commands at `.claude/hooks/confine-bash.sh`.
It fires before every Bash tool call and cannot be bypassed.

Rules:
- cd to absolute paths outside the project root → DENIED
- ../ traversal that escapes the project root → DENIED
- Reading absolute paths outside the project root → DENIED
- Writing or creating files at absolute paths outside the project root (including `/tmp` and `/var/tmp`) → DENIED
- All relative paths and paths under the project root → ALLOWED

File creation policy:
- Create every scratch file, temporary file, note, JSON artifact, and shell output only inside the current project workspace root / `cwd`
- Never write to `/tmp`, `/var/tmp`, or any other absolute path outside the project workspace
- If temporary storage is needed, create a subdirectory under the project workspace and use that instead

If a task requires access outside the project root, stop and ask the user to
explicitly grant that path. Do not attempt to work around this hook.
