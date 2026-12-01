import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const src = path.resolve(__dirname, '../src-tauri/sidecar/sidecar.py');
const destDir = path.resolve(__dirname, '../src-tauri/target/debug/sidecar');
const dest = path.join(destDir, 'sidecar.py');

if (!fs.existsSync(src)) {
  console.error(`Sidecar source not found: ${src}`);
  process.exit(1);
}

fs.mkdirSync(destDir, { recursive: true });
fs.copyFileSync(src, dest);
console.log(`Copied sidecar.py to ${dest}`);
