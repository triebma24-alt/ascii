// Startet das Python-Programm in einem eigenen Fenster außerhalb von VS Code.
const { execFile } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const vscode = require('vscode');

const HAS_PYTHON = 'import sys; sys.exit(sys.version_info < (3, 10))';
const HAS_NUMPY = `import numpy; ${HAS_PYTHON}`;

function run(file, args, timeout = 20000) {
  return new Promise((resolve) => {
    execFile(file, args, { timeout, windowsHide: true }, (error, stdout, stderr) => {
      resolve({ ok: !error, output: `${stdout}${stderr}`.trim() || (error ? error.message : '') });
    });
  });
}

async function findPython(configured) {
  const candidates = configured
    ? [[configured]]
    : process.platform === 'win32'
      ? [['python'], ['py', '-3']]
      : [['python3'], ['python']];
  for (const [file, ...args] of candidates) {
    if ((await run(file, [...args, '-c', HAS_PYTHON])).ok) return { file, args };
  }
  throw new Error(
    configured
      ? `Unter "${configured}" gibt es kein Python 3.10 oder neuer.`
      : 'Python 3.10 oder neuer wurde nicht gefunden.'
  );
}

// Nutzt ein Python mit numpy. Fehlt es, entsteht einmalig eine eigene Umgebung
// im Speicherbereich der Extension; das System-Python bleibt unverändert.
async function prepareRuntime(context, configured) {
  const venv = path.join(context.globalStorageUri.fsPath, 'venv');
  const own = path.join(venv, ...(process.platform === 'win32' ? ['Scripts', 'python.exe'] : ['bin', 'python']));
  if (!configured && fs.existsSync(own) && (await run(own, ['-c', HAS_NUMPY])).ok) {
    return { file: own, args: [] };
  }
  const python = await findPython(configured);
  if ((await run(python.file, [...python.args, '-c', HAS_NUMPY])).ok) return python;

  return vscode.window.withProgress(
    { location: vscode.ProgressLocation.Notification, title: 'Koi-Teich: numpy wird einmalig eingerichtet …' },
    async () => {
      fs.mkdirSync(context.globalStorageUri.fsPath, { recursive: true });
      const requirements = context.asAbsolutePath(path.join('python', 'requirements.txt'));
      const steps = [
        [python.file, [...python.args, '-m', 'venv', '--clear', venv]],
        [own, ['-m', 'pip', 'install', '--disable-pip-version-check', '-r', requirements]],
      ];
      for (const [file, args] of steps) {
        const result = await run(file, args, 300000);
        if (!result.ok) throw new Error(`Einrichtung fehlgeschlagen: ${result.output.slice(-400)}`);
      }
      return { file: own, args: [] };
    }
  );
}

function animationArgs(config) {
  return [
    '--light', config.get('light'), '--koi', String(config.get('koi')),
    '--charset', config.get('charset'), '--fps', String(config.get('fps')),
    ...(config.get('rain') ? ['--rain'] : []),
    ...(config.get('mouse') ? [] : ['--no-mouse']),
  ];
}

async function open(context) {
  const config = vscode.workspace.getConfiguration('koiTeich');
  const python = await prepareRuntime(context, config.get('pythonPath').trim());
  const script = context.asAbsolutePath(path.join('python', 'koi_teich', 'main.py'));
  const args = [...python.args, script, ...animationArgs(config)];
  if (process.platform === 'win32') {
    const result = await run(python.file, [...args, '--window']);
    if (!result.ok) throw new Error(result.output);
    return;
  }
  // Ohne Windows-Konsole: Terminal im Editorbereich in ein eigenes Fenster verschieben.
  const terminal = vscode.window.createTerminal({
    name: 'Koi-Teich', shellPath: python.file, shellArgs: args,
    location: vscode.TerminalLocation.Editor,
  });
  terminal.show();
  await vscode.commands.executeCommand('workbench.action.moveEditorToNewWindow');
}

function activate(context) {
  let busy = false;
  const command = vscode.commands.registerCommand('koiTeich.open', async () => {
    if (busy) return;
    busy = true;
    try {
      await open(context);
    } catch (error) {
      vscode.window.showErrorMessage(`Koi-Teich: ${error.message}`);
    } finally {
      busy = false;
    }
  });
  const button = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 0);
  button.text = '$(ripple) Koi-Teich';
  button.tooltip = 'Koi-Teich in eigenem Fenster öffnen';
  button.command = 'koiTeich.open';
  button.show();
  context.subscriptions.push(command, button);
}

module.exports = { activate, deactivate() {} };
