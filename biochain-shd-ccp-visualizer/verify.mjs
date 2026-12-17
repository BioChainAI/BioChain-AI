// Checks this folder's copy of the BioChain AI · SHD-CCP architecture visualizer against its version record.
// The same file sits in every copy: the root (BioChainAI/BioChain-AI, biochain-shd-ccp-visualizer/, which keeps the
// version ledger VERSION.json) and the pinned copy (BioChainAI/SHD-CCP, biochain-shd-ccp-visualizer/, which keeps VENDOR.json).
//
//   node verify.mjs                 offline: each file's SHA-256 matches this folder's record, and the version
//                                   stamped in index.html matches it
//   node verify.mjs --root <dir>    a copy also checks that the root ledger in <dir> (a checkout of the root folder)
//                                   lists its version with the same SHA-256s
//   node verify.mjs --online        the same, reading the root ledger from the root repository's main branch
//
// Exit codes: 0 every check passed, 1 a check failed, 2 the record or the root ledger could not be read.
import { readFileSync, existsSync } from 'node:fs';
import { createHash } from 'node:crypto';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT_RAW = 'https://raw.githubusercontent.com/BioChainAI/BioChain-AI/main/biochain-shd-ccp-visualizer/VERSION.json';
const args = process.argv.slice(2);
const sha = (file) => createHash('sha256').update(readFileSync(path.join(HERE, file))).digest('hex');
const fails = [];
const check = (ok, text) => { console.log(`${ok ? 'ok  ' : 'FAIL'} ${text}`); if (!ok) fails.push(text); };
const quit = (text) => { console.log(`error ${text}`); process.exit(2); };

const stamp = (() => {
    const m = readFileSync(path.join(HERE, 'index.html'), 'utf8').match(/<script type="application\/json" id="shdccp-visualizer-manifest">([\s\S]*?)<\/script>/);
    try { return JSON.parse(m[1]).version; } catch { return null; }
})();

function checkEntry(entry, where) {
    if (!entry) { check(false, `${where} lists version ${stamp}`); return; }
    for (const [file, want] of Object.entries(entry.files || {})) check(sha(file) === want, `${file} matches ${where} (${want.slice(0, 16)}…)`);
}

const isRoot = existsSync(path.join(HERE, 'VERSION.json'));
if (isRoot) {
    let ledger;
    try { ledger = JSON.parse(readFileSync(path.join(HERE, 'VERSION.json'), 'utf8')); } catch (e) { quit(`VERSION.json: ${e.message}`); }
    check(stamp === ledger.current, `index.html is stamped ${stamp}, the ledger's current version is ${ledger.current}`);
    checkEntry(ledger.versions.find((v) => v.version === ledger.current), 'the root ledger');
} else {
    let pin;
    try { pin = JSON.parse(readFileSync(path.join(HERE, 'VENDOR.json'), 'utf8')); } catch (e) { quit(`VENDOR.json: ${e.message}`); }
    check(stamp === pin.version, `index.html is stamped ${stamp}, the pin says ${pin.version}`);
    checkEntry({ files: pin.files }, 'VENDOR.json');
    const at = args.indexOf('--root');
    let ledger = null;
    if (at >= 0) {
        try { ledger = JSON.parse(readFileSync(path.join(path.resolve(args[at + 1] || ''), 'VERSION.json'), 'utf8')); } catch (e) { quit(`root ledger: ${e.message}`); }
    } else if (args.includes('--online')) {
        try { const r = await fetch(ROOT_RAW); if (!r.ok) throw new Error(`HTTP ${r.status}`); ledger = await r.json(); } catch (e) { quit(`root ledger ${ROOT_RAW}: ${e.message}`); }
    }
    if (ledger) {
        const entry = ledger.versions.find((v) => v.version === pin.version);
        checkEntry(entry, `the root ledger (${pin.root.repository})`);
        if (entry) for (const [file, want] of Object.entries(entry.files || {})) {
            const mine = pin.files[file];
            check(mine === want, `VENDOR.json and the root ledger agree on ${file}`);
        }
        if (ledger.current !== pin.version) console.log(`note the root's current version is ${ledger.current}; this copy is ${pin.version}`);
    }
}
if (fails.length) { console.log(`${fails.length} check(s) failed`); process.exit(1); }
console.log(isRoot ? 'root copy verified' : 'copy verified');
