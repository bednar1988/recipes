import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const html = readFileSync(new URL('../frontend/index.html', import.meta.url), 'utf8');
const start = html.indexOf('function escapeHtml(s)');
const end = html.indexOf('\n}\n', start);
assert(start >= 0 && end > start, 'escapeHtml function must exist');
const context = {};
vm.createContext(context);
vm.runInContext(`${html.slice(start, end + 3)}\nthis.escapeHtml = escapeHtml;`, context);

const escaped = context.escapeHtml('" onfocus="globalThis.pwned=1" <b>&');
assert.equal(
  escaped,
  '&quot; onfocus=&quot;globalThis.pwned=1&quot; &lt;b&gt;&amp;'
);
assert(!escaped.includes('"'));
assert(!escaped.includes('<'));
assert(!escaped.includes('>'));
console.log('Frontend escaping: OK');
