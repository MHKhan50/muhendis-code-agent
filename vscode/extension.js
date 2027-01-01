// MÜHENDİS in VS Code: each command runs the MÜHENDİS command line in a terminal at the workspace folder,
// so the output, and any file it writes (CODEMAP.md, a test skeleton), is where you are working.
const vscode = require("vscode");

const COMMANDS = {
  "muhendis.test": ["test"],
  "muhendis.locate": ["locate", "--top", "5"],
  "muhendis.scan": ["scan"],
  "muhendis.map": ["map"],
  "muhendis.coverage": ["coverage"],
  "muhendis.suggestTests": null, // built from git diff below
};

function quote(arg) {
  return /^[A-Za-z0-9_./:=-]+$/.test(arg) ? arg : "'" + arg.replace(/'/g, "'\\''") + "'";
}

function terminal() {
  const name = "MÜHENDİS";
  return vscode.window.terminals.find((t) => t.name === name) || vscode.window.createTerminal({ name });
}

function activate(context) {
  for (const [id, args] of Object.entries(COMMANDS)) {
    context.subscriptions.push(
      vscode.commands.registerCommand(id, () => {
        const folder = vscode.workspace.workspaceFolders && vscode.workspace.workspaceFolders[0];
        if (!folder) {
          vscode.window.showWarningMessage("Open a project folder first.");
          return;
        }
        const exe = vscode.workspace.getConfiguration("muhendis").get("command") || "muhendis";
        const root = quote(folder.uri.fsPath);
        const t = terminal();
        t.show(true);
        if (id === "muhendis.suggestTests") {
          t.sendText(`cd ${root} && git diff > .muhendis-fix.diff && ${quote(exe)} suggest-tests .muhendis-fix.diff` +
                     ` --root ${root} --out tests/test_suggested.py`);
        } else {
          t.sendText(`cd ${root} && ${[exe, ...args, "--root", folder.uri.fsPath].map(quote).join(" ")}`);
        }
      })
    );
  }
}

function deactivate() {}

module.exports = { activate, deactivate };
