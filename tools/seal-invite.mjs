// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Schism-Labs-AI
// Seals a Discord invite for the developer-hub gate (src/util/devhub-gate.js) and checks a sealed value.
//
//   node tools/seal-invite.mjs <invite URL>      prints the value for the page's data-sealed attribute
//                                               (a new random seed each run)
//   node tools/seal-invite.mjs --check <value>   prints the invite a sealed value holds, or exits 1
//
// Paste only the sealed value into the page: the plain invite must not be committed (tests/static/sealed-invites.mjs
// checks for one). Discord invites can expire; create the invite with "Expire after: Never".
import { randomBytes } from "node:crypto";
import { seal, unseal } from "../src/util/devhub-gate.js";

const [first, second] = process.argv.slice(2);
if (first === "--check" && second) {
    const url = unseal(second);
    if (!url) { console.error("not a sealed Discord invite"); process.exit(1); }
    console.log(url);
} else if (first && first !== "--check") {
    let seed = 0n;
    while (seed === 0n) seed = randomBytes(8).readBigUInt64BE();
    try { console.log(seal(first, seed)); } catch (e) { console.error(e.message); process.exit(1); }
} else {
    console.error("usage: node tools/seal-invite.mjs <invite URL> | --check <sealed value>");
    process.exit(2);
}
