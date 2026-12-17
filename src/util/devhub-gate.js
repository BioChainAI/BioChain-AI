// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Schism-Labs-AI
/**
 * Developer-hub gate — a pseudo-CAPTCHA on the 64-bit SHD-CCP cube that shows a sealed Discord invite.
 * ----------------------------------------------------------------------------
 * A 64-bit SHD-CCP word is drawn as a 4×4×4 cube of codons: bit i sits at column x = i & 3, row y = (i >> 2) & 3
 * and layer z = i >> 4, so i = x + 4y + 16z. The check shows a target cube with three codons lit at random, and
 * the visitor lights the same codons in their own cube. When the visitor's word equals the target word the
 * invite is unsealed and shown.
 *
 * The invite is never stored as text. The page holds it sealed (data-sealed): its bytes XORed with a keystream
 * drawn from a 64-bit seed, written as hex, so crawlers that harvest invite links from page source or from the
 * repository find nothing to match. Only clicks and key presses from a real input device count (event.isTrusted),
 * and a check solved faster than a person could solve it is refused and replaced with a new pattern.
 *
 * This is friction, not a security boundary: a script that runs the page can unseal the invite itself. It suits
 * links that are public but should not be harvested.
 *
 * The same file is in BioChainAI/BioChain-AI (src/util/devhub-gate.js) and BioChainAI/SHD-CCP
 * (assets/devhub-gate.js). A page mounts it with
 *   <div data-devhub-gate data-hub="SHD-CCP dev hub" data-sealed="…">text shown without JavaScript</div>
 *   <script type="module" src="…/devhub-gate.js"></script>
 * and a new invite is sealed with tools/seal-invite.mjs (BioChain-AI) or scripts/seal-invite.mjs (SHD-CCP).
 *
 * The cube, the seal and the check's rules are DOM-free, so Node can test them.
 */

export const CODONS = 64;
export const TARGET_CODONS = 3;
export const MIN_SOLVE_MS = 1500;

const MASK = (1n << 64n) - 1n;
const INVITE = /^https:\/\/discord\.gg\/[A-Za-z0-9-]{2,32}$/;
const SEALED = /^([0-9a-f]{16})\.((?:[0-9a-f]{2})+)$/;

/* ---------- the cube ---------- */

export const indexOf = (x, y, z) => x + 4 * y + 16 * z;
export const coordOf = (i) => ({ x: i & 3, y: (i >> 2) & 3, z: i >> 4 });
export function codonLabel(i) {
    const { x, y, z } = coordOf(i);
    return `layer ${z + 1}, row ${y + 1}, column ${x + 1}`;
}
export const hex64 = (word) => "0x" + (BigInt(word) & MASK).toString(16).toUpperCase().padStart(16, "0");
export function bitsOf(word) {
    const out = [];
    for (let i = 0; i < CODONS; i++) if ((word >> BigInt(i)) & 1n) out.push(i);
    return out;
}

/* ---------- the seal ---------- */

// xorshift64* keystream: eight bytes from each 64-bit output, low byte first.
function keystream(seed, length) {
    let s = BigInt(seed) & MASK;
    if (s === 0n) throw new RangeError("the seed must not be zero");
    const out = new Uint8Array(length);
    for (let n = 0; n < length; n += 8) {
        s ^= s >> 12n;
        s ^= (s << 25n) & MASK;
        s ^= s >> 27n;
        const word = (s * 0x2545f4914f6cdd1dn) & MASK;
        for (let k = 0; k < 8 && n + k < length; k++) out[n + k] = Number((word >> BigInt(8 * k)) & 0xffn);
    }
    return out;
}

const toHex = (bytes) => Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");

/** Seals a Discord invite URL under a non-zero 64-bit seed: "<seed, 16 hex digits>.<sealed bytes in hex>". */
export function seal(url, seed) {
    if (!INVITE.test(url)) throw new TypeError("not a Discord invite URL of the form https://discord.gg/<code>");
    const bytes = new TextEncoder().encode(url);
    const ks = keystream(seed, bytes.length);
    return (BigInt(seed) & MASK).toString(16).padStart(16, "0") + "." + toHex(bytes.map((b, i) => b ^ ks[i]));
}

/** The invite URL a sealed value holds, or null when the value is malformed or does not hold a Discord invite. */
export function unseal(sealed) {
    const m = SEALED.exec(String(sealed ?? "").trim());
    if (!m) return null;
    const seed = BigInt("0x" + m[1]);
    if (seed === 0n) return null;
    const bytes = Uint8Array.from(m[2].match(/../g), (h) => parseInt(h, 16));
    const ks = keystream(seed, bytes.length);
    let url;
    try { url = new TextDecoder("utf-8", { fatal: true }).decode(bytes.map((b, i) => b ^ ks[i])); } catch { return null; }
    return INVITE.test(url) ? url : null;
}

/* ---------- the check ---------- */

function cryptoRandom() {
    const a = new Uint32Array(1);
    globalThis.crypto.getRandomValues(a);
    return a[0] / 2 ** 32;
}

/** A word with `count` distinct codons lit, chosen with `random` (a function returning [0, 1)). */
export function randomTarget(count = TARGET_CODONS, random = cryptoRandom) {
    let word = 0n;
    for (let lit = 0; lit < count;) {
        const bit = 1n << BigInt(Math.min(CODONS - 1, Math.floor(random() * CODONS)));
        if (!(word & bit)) { word |= bit; lit++; }
    }
    return word;
}

/**
 * One round of the check. toggle(i, { trusted, at }) flips codon i when the input is trusted and the round is
 * open, and returns the round's state: "open", "solved", or "too-fast" when the word matched the target sooner
 * than minMs after the round started.
 */
export function createCheck({ target, startedAt = 0, minMs = MIN_SOLVE_MS }) {
    let word = 0n;
    let state = "open";
    return {
        target,
        get word() { return word; },
        get state() { return state; },
        progress() {
            return { hit: bitsOf(word & target).length, extra: bitsOf(word & ~target & MASK).length, count: bitsOf(target).length };
        },
        toggle(i, { trusted, at }) {
            if (state !== "open" || trusted !== true || !Number.isInteger(i) || i < 0 || i >= CODONS) return state;
            word ^= 1n << BigInt(i);
            if (word === target) state = at - startedAt < minMs ? "too-fast" : "solved";
            return state;
        },
    };
}

/* ---------- the page ---------- */

const STYLE = `
.dhg{--dhg-accent:var(--devhub-accent,#22d3ee);--dhg-on:var(--devhub-on,#10b981);--dhg-fg:var(--devhub-fg,#e2e8f0);--dhg-muted:var(--devhub-muted,#94a3b8);--dhg-line:var(--devhub-line,rgba(148,163,184,.3));--dhg-cell:var(--devhub-cell,rgba(15,23,42,.7));color:var(--dhg-fg);font-size:.95rem;line-height:1.55;text-align:left}
.dhg p{margin:0 0 .75em}
.dhg code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:.88em}
.dhg-task,.dhg-targets{color:var(--dhg-muted)}
.dhg-cubes{display:flex;flex-wrap:wrap;gap:20px 36px;margin:16px 0}
.dhg-cap{font:600 .72rem/1.2 ui-monospace,SFMono-Regular,Menlo,monospace;letter-spacing:.12em;text-transform:uppercase;color:var(--dhg-muted);margin:0 0 8px}
.dhg-layers{display:grid;grid-template-columns:repeat(2,max-content);gap:12px 16px}
.dhg-layer-name{display:block;font:.7rem/1.2 ui-monospace,SFMono-Regular,Menlo,monospace;color:var(--dhg-muted);margin-bottom:4px}
.dhg-grid{display:grid;grid-template-columns:repeat(4,var(--dhg-s));gap:4px}
.dhg-target{--dhg-s:16px}
.dhg-input{--dhg-s:28px}
.dhg-cell{box-sizing:border-box;display:block;width:var(--dhg-s);height:var(--dhg-s);margin:0;padding:0;border:1px solid var(--dhg-line);border-radius:5px;background:var(--dhg-cell)}
.dhg-target .dhg-cell.dhg-on{background:var(--dhg-on);border-color:var(--dhg-on)}
button.dhg-cell{cursor:pointer;font:inherit;color:inherit}
button.dhg-cell:hover{border-color:var(--dhg-accent)}
button.dhg-cell:focus-visible,.dhg-btn:focus-visible,.dhg-link:focus-visible{outline:2px solid var(--dhg-accent);outline-offset:2px}
button.dhg-cell[aria-pressed="true"]{background:var(--dhg-accent);border-color:var(--dhg-accent)}
.dhg-btn{font:inherit;font-size:.85rem;padding:6px 14px;border:1px solid var(--dhg-line);border-radius:8px;background:transparent;color:var(--dhg-fg);cursor:pointer}
.dhg-btn:hover{border-color:var(--dhg-accent)}
.dhg-msg{min-height:1.5em;margin-top:.75em;color:var(--dhg-muted)}
.dhg-link{display:inline-block;padding:10px 18px;border-radius:8px;background:var(--dhg-accent);color:#04121a;font-weight:600;text-decoration:none}
.dhg-link:hover{filter:brightness(1.1);text-decoration:none}
@media (max-width:480px){.dhg-input{--dhg-s:24px}}
`;

function ensureStyle(doc) {
    if (doc.getElementById("devhub-gate-style")) return;
    const style = doc.createElement("style");
    style.id = "devhub-gate-style";
    style.textContent = STYLE;
    doc.head.append(style);
}

function element(doc, tag, className, text) {
    const node = doc.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
}

function cube(doc, kind, makeCell) {
    const wrap = element(doc, "div", `dhg-cube dhg-${kind}`);
    const layers = element(doc, "div", "dhg-layers");
    for (let z = 0; z < 4; z++) {
        const layer = element(doc, "div", "dhg-layer");
        layer.append(element(doc, "span", "dhg-layer-name", `Layer ${z + 1}`));
        const grid = element(doc, "div", "dhg-grid");
        for (let y = 0; y < 4; y++) for (let x = 0; x < 4; x++) grid.append(makeCell(indexOf(x, y, z)));
        layer.append(grid);
        layers.append(layer);
    }
    wrap.append(layers);
    return { wrap, layers };
}

/** Builds the check inside `root` (an element with data-sealed and data-hub) and returns a handle for tests. */
export function mount(root, { now = () => performance.now(), random = cryptoRandom } = {}) {
    const doc = root.ownerDocument;
    const url = unseal(root.dataset.sealed);
    const hub = root.dataset.hub || "developer hub";
    root.textContent = "";
    root.classList.add("dhg");
    ensureStyle(doc);
    if (!url) {
        root.append(element(doc, "p", "dhg-msg", "The invite on this page could not be read. Please report it on GitHub."));
        return null;
    }

    const uid = Math.floor(random() * 1e9).toString(36);
    const task = element(doc, "p", "dhg-task",
        `Light the ${TARGET_CODONS} codons that glow in the target cube, then the invite appears. Each codon is one bit of a ` +
        "64-bit SHD-CCP word: bit = column + 4 × row + 16 × layer, counting from 0.");

    const targetCells = [];
    const target = cube(doc, "target", (i) => {
        const cell = element(doc, "span", "dhg-cell");
        cell.dataset.bit = String(i);
        targetCells[i] = cell;
        return cell;
    });
    target.wrap.setAttribute("aria-hidden", "true");
    target.wrap.prepend(element(doc, "p", "dhg-cap", "Target"));

    const inputCells = [];
    const input = cube(doc, "input", (i) => {
        const cell = element(doc, "button", "dhg-cell");
        cell.type = "button";
        cell.dataset.bit = String(i);
        cell.setAttribute("aria-pressed", "false");
        cell.setAttribute("aria-label", `Codon ${codonLabel(i)}`);
        cell.addEventListener("click", (event) => onToggle(i, event));
        inputCells[i] = cell;
        return cell;
    });
    const caption = element(doc, "p", "dhg-cap", "Your cube");
    caption.id = `dhg-cap-${uid}`;
    input.layers.setAttribute("role", "group");
    input.layers.setAttribute("aria-labelledby", caption.id);
    input.wrap.prepend(caption);

    const cubes = element(doc, "div", "dhg-cubes");
    cubes.append(target.wrap, input.wrap);
    const targets = element(doc, "p", "dhg-targets");
    const word = element(doc, "p", "dhg-word");
    word.setAttribute("aria-live", "polite");
    const again = element(doc, "button", "dhg-btn", "New pattern");
    again.type = "button";
    again.addEventListener("click", () => fresh(""));
    const msg = element(doc, "p", "dhg-msg");
    msg.setAttribute("role", "status");
    root.append(task, cubes, targets, word, again, msg);

    let check;
    function render() {
        for (let i = 0; i < CODONS; i++) {
            targetCells[i].classList.toggle("dhg-on", Boolean((check.target >> BigInt(i)) & 1n));
            inputCells[i].setAttribute("aria-pressed", String(Boolean((check.word >> BigInt(i)) & 1n)));
        }
        targets.textContent = "Target codons: " + bitsOf(check.target).map(codonLabel).join("; ") + ".";
        const { hit, extra, count } = check.progress();
        word.textContent = `Your word ${hex64(check.word)} · ${hit} of ${count} target codons lit` + (extra ? ` · ${extra} extra` : "");
    }
    function fresh(message) {
        check = createCheck({ target: randomTarget(TARGET_CODONS, random), startedAt: now() });
        render();
        msg.textContent = message;
    }
    function onToggle(i, event) {
        const state = check.toggle(i, { trusted: event.isTrusted, at: now() });
        render();
        if (state === "solved") reveal();
        else if (state === "too-fast") fresh("That was quicker than a person can click, so here is a new pattern.");
    }
    function reveal() {
        const passed = element(doc, "p", "dhg-task");
        passed.append("Check passed: your word ", element(doc, "code", "", hex64(check.word)), " matches the target.");
        const link = element(doc, "a", "dhg-link", `Join the ${hub} on Discord`);
        link.href = url;
        link.target = "_blank";
        link.rel = "noopener noreferrer nofollow";
        const shown = element(doc, "p", "dhg-targets");
        shown.append("Invite: ", element(doc, "code", "", url.replace(/^https:\/\//, "")));
        const linkLine = element(doc, "p");
        linkLine.append(link);
        root.replaceChildren(passed, linkLine, shown);
        link.focus();
    }

    fresh("");
    return { get check() { return check; }, fresh };
}

if (typeof document !== "undefined") {
    const start = () => document.querySelectorAll("[data-devhub-gate]").forEach((root) => mount(root));
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start, { once: true });
    else start();
}
