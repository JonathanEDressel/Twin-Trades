// Fails the build if dist/ contains anything that must not be published:
// source maps, inline <script> in index.html, or values that look like secrets.
import { readdirSync, readFileSync, statSync } from 'node:fs';
import path from 'node:path';

const dist = path.resolve(import.meta.dirname, '..', 'dist');
const problems = [];

function walk(dir) {
  for (const name of readdirSync(dir)) {
    const full = path.join(dir, name);
    if (statSync(full).isDirectory()) walk(full);
    else check(full);
  }
}

const SECRET_PATTERNS = [
  [/-----BEGIN [A-Z ]*PRIVATE KEY-----/, 'private key'],
  [/AKIA[0-9A-Z]{16}/, 'AWS access key id'],
  [/\bsk_(live|test)_[0-9a-zA-Z]{16,}/, 'API secret key'],
  [/\b(JWT_SECRET|BROKERAGE_ENCRYPTION_KEY|PASSWORD_PEPPER|DB_PASSWORD)\b/, 'server secret name'],
];

function check(file) {
  const rel = path.relative(dist, file);
  if (file.endsWith('.map')) problems.push(`${rel}: source map`);
  if (!/\.(html|js|css|txt|json)$/.test(file)) return;
  const text = readFileSync(file, 'utf8');
  if (/sourceMappingURL=/.test(text)) problems.push(`${rel}: sourceMappingURL comment`);
  for (const [re, what] of SECRET_PATTERNS) if (re.test(text)) problems.push(`${rel}: looks like a ${what}`);
  if (file.endsWith('.html')) {
    for (const m of text.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/g)) {
      if (!/\bsrc=/.test(m[1]) || m[2].trim()) problems.push(`${rel}: inline <script>`);
    }
    if (/<style\b/.test(text) || /\sstyle=/.test(text)) problems.push(`${rel}: inline style`);
    if (!/name="robots" content="noindex/.test(text)) problems.push(`${rel}: missing noindex`);
  }
}

walk(dist);
if (problems.length) {
  console.error('dist/ check failed:\n  ' + problems.join('\n  '));
  process.exit(1);
}
console.log('dist/ check passed: no source maps, inline scripts or secrets.');
