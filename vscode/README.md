# MÜHENDİS for VS Code

Runs MÜHENDİS from the command palette (Cmd+Shift+P, type "MÜHENDİS"). Each command runs in a terminal at the
open folder, so output and written files (CODEMAP.md, a test skeleton) appear where you work.

## Install (no marketplace needed)

```bash
cd vscode
npx --yes @vscode/vsce package          # makes muhendis-0.1.0.vsix
code --install-extension muhendis-0.1.0.vsix
```

If `muhendis` is installed in a virtual environment, set **Settings → MÜHENDİS → Command** to its full path, for
example `~/Developer/muhendis-code-agent/.venv/bin/muhendis`.
