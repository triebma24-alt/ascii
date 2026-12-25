// Prüft die Startlogik mit einem nachgebauten vscode-Modul und einem falschen Python.
const assert = require('node:assert');
const childProcess = require('node:child_process');
const Module = require('node:module');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');

function load(answers, settings = {}) {
  const calls = [];
  const errors = [];
  const commands = {};
  const values = { light: 'nacht', koi: 5, rain: false, charset: 'ascii', fps: 25, mouse: true, pythonPath: '', ...settings };
  const vscode = {
    ProgressLocation: { Notification: 1 }, StatusBarAlignment: { Right: 2 }, TerminalLocation: { Editor: 2 },
    commands: {
      registerCommand: (id, fn) => { commands[id] = fn; return {}; },
      executeCommand: async (id) => calls.push(id),
    },
    window: {
      createStatusBarItem: () => ({ show() {} }),
      createTerminal: (options) => { calls.push(options); return { show() {} }; },
      showErrorMessage: (text) => errors.push(text),
      withProgress: (_, task) => task(),
    },
    workspace: { getConfiguration: () => ({ get: (key) => values[key] }) },
  };
  const realLoad = Module._load;
  Module._load = (name, ...rest) => {
    if (name === 'vscode') return vscode;
    if (name === 'node:child_process') {
      return {
        execFile: (file, args, _options, done) => {
          calls.push([file, ...args].join(' '));
          const ok = answers([file, ...args].join(' '));
          setImmediate(() => done(ok ? null : new Error('Fehler'), '', ''));
        },
      };
    }
    return realLoad(name, ...rest);
  };
  const file = require.resolve('../extension.js');
  delete require.cache[file];
  try {
    require(file).activate({
      subscriptions: [],
      globalStorageUri: { fsPath: path.join(os.tmpdir(), 'koi-teich-test') },
      asAbsolutePath: (p) => path.join('/ext', p),
    });
  } finally {
    Module._load = realLoad;
  }
  return { calls, errors, open: commands['koiTeich.open'] };
}

const windows = { skip: process.platform !== 'win32' };

test('startet direkt, wenn numpy vorhanden ist', windows, async () => {
  const { calls, errors, open } = load(() => true);
  await open();
  assert.deepEqual(errors, []);
  assert.match(calls.at(-1), /^python .*main\.py --light nacht --koi 5 --charset ascii --fps 25 --window$/);
  assert.ok(!calls.some((call) => call.includes('pip')));
});

test('richtet numpy in eigener Umgebung ein', windows, async () => {
  const { calls, errors, open } = load((call) => !call.includes('import numpy'));
  await open();
  assert.deepEqual(errors, []);
  assert.ok(calls.some((call) => call.includes('-m venv')));
  assert.ok(calls.some((call) => call.includes('pip install') && call.includes('requirements.txt')));
  assert.match(calls.at(-1), /koi-teich-test.*python\.exe .*--window$/);
});

test('gibt Regen und ausgeschaltete Maus weiter', windows, async () => {
  const { calls, open } = load(() => true, { mouse: false, rain: true });
  await open();
  assert.match(calls.at(-1), /--fps 25 --rain --no-mouse --window$/);
});

test('meldet fehlendes Python verständlich', async () => {
  const { errors, open } = load(() => false);
  await open();
  assert.match(errors[0], /Python 3\.10 oder neuer wurde nicht gefunden/);
});

test('nutzt den eingestellten Python-Pfad', windows, async () => {
  const { calls, open } = load(() => true, { pythonPath: 'C:\\py\\python.exe' });
  await open();
  assert.ok(calls.every((call) => call.startsWith('C:\\py\\python.exe')));
});
