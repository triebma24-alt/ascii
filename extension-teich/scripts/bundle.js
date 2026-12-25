// Kopiert die Python-Quellen in die Extension, damit sie ohne das Repo läuft.
const fs = require('node:fs');
const path = require('node:path');

const root = path.resolve(__dirname, '..', '..');
const target = path.resolve(__dirname, '..', 'python');
fs.rmSync(target, { recursive: true, force: true });
for (const name of ['eye_anim', 'eye_claude', 'koi_teich']) {
  fs.cpSync(path.join(root, 'src', name), path.join(target, name), {
    recursive: true,
    filter: (file) => path.basename(file) !== '__pycache__',
  });
}
fs.copyFileSync(path.join(root, 'requirements.txt'), path.join(target, 'requirements.txt'));
