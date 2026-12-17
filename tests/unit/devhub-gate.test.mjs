// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Schism-Labs-AI
// devhub-gate.js: the 64-bit SHD-CCP cube check that shows the sealed developer-hub invite. Checks the cube's
// bit layout, the seal (it round-trips, carries no readable invite and refuses what is not a Discord invite), the
// check's rules (only trusted input counts, a solve faster than a person is refused), and index.html: it mounts
// one gate whose sealed value holds the BioChain AI dev hub invite, compared by SHA-256 so the plain invite is
// never written in the repository.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import * as G from "../../src/util/devhub-gate.js";

const sha256 = (text) => createHash("sha256").update(text).digest("hex");
const BIOCHAIN_INVITE_SHA256 = "4a0bbd0e63c3b860bac63f1f5a56509889f2f6f66d680c690af94ed5997c21a3";
const EXAMPLE = "https://discord.gg/Example-Code1";
const sequence = (...values) => { let n = 0; return () => values[n++ % values.length]; };

test("codon index and coordinates are inverse over the 64 bits of the word", () => {
  for (let i = 0; i < G.CODONS; i++) {
    const { x, y, z } = G.coordOf(i);
    assert.ok([x, y, z].every((v) => v >= 0 && v < 4));
    assert.equal(G.indexOf(x, y, z), i);
  }
  assert.equal(G.indexOf(3, 3, 3), 63);
  assert.equal(G.codonLabel(0), "layer 1, row 1, column 1");
  assert.equal(G.codonLabel(G.indexOf(1, 2, 3)), "layer 4, row 3, column 2");
  assert.equal(G.hex64(1n << 63n), "0x8000000000000000");
  assert.equal(G.hex64(0x2an), "0x000000000000002A");
  assert.deepEqual(G.bitsOf((1n << 63n) | (1n << 16n) | 1n), [0, 16, 63]);
});

test("seal and unseal round-trip, and the sealed value carries no readable invite", () => {
  const sealed = G.seal(EXAMPLE, 0x0123456789abcdefn);
  assert.match(sealed, /^0123456789abcdef\.[0-9a-f]+$/);
  assert.doesNotMatch(sealed, /discord/i);
  assert.equal(G.unseal(sealed), EXAMPLE);
  assert.equal(G.unseal(` ${sealed}\n`), EXAMPLE);
  assert.notEqual(G.seal(EXAMPLE, 0xfedcba9876543210n).split(".")[1], sealed.split(".")[1]);
});

test("unseal refuses malformed values and values that do not hold a Discord invite", () => {
  const sealed = G.seal(EXAMPLE, 0x0123456789abcdefn);
  const [seed, body] = sealed.split(".");
  for (const bad of [undefined, null, "", "xyz", seed, `${seed}.`, `${seed}.${body}0`, `${seed.toUpperCase()}.${body}`,
    `0000000000000000.${body}`, `${seed}.${(parseInt(body.slice(0, 2), 16) ^ 1).toString(16).padStart(2, "0")}${body.slice(2)}`]) {
    assert.equal(G.unseal(bad), null, String(bad));
  }
  assert.throws(() => G.seal("https://example.com/invite", 1n), TypeError);
  assert.throws(() => G.seal("http://discord.gg/abc", 1n), TypeError);
  assert.throws(() => G.seal(EXAMPLE, 0n), RangeError);
});

test("randomTarget lights exactly the requested number of distinct codons", () => {
  assert.deepEqual(G.bitsOf(G.randomTarget(3, sequence(0, 0, 0.5, 0.5, 0.999999))), [0, 32, 63]);
  assert.deepEqual(G.bitsOf(G.randomTarget(1, sequence(1))), [63]);
  for (let n = 0; n < 200; n++) assert.equal(G.bitsOf(G.randomTarget()).length, G.TARGET_CODONS);
});

test("the check counts only trusted input and refuses a solve faster than a person", () => {
  const target = (1n << 5n) | (1n << 20n) | (1n << 47n);
  const human = G.createCheck({ target, startedAt: 1000 });
  assert.equal(human.toggle(5, { trusted: false, at: 5000 }), "open");
  assert.equal(human.word, 0n);
  assert.equal(human.toggle(5, { trusted: true, at: 3000 }), "open");
  assert.equal(human.toggle(6, { trusted: true, at: 3100 }), "open");
  assert.deepEqual(human.progress(), { hit: 1, extra: 1, count: 3 });
  assert.equal(human.toggle(6, { trusted: true, at: 3200 }), "open");
  assert.equal(human.toggle(20, { trusted: true, at: 3300 }), "open");
  assert.equal(human.toggle(64, { trusted: true, at: 3350 }), "open");
  assert.equal(human.toggle(47, { trusted: true, at: 1000 + G.MIN_SOLVE_MS }), "solved");
  assert.equal(human.toggle(47, { trusted: true, at: 9000 }), "solved", "a solved round stays solved");

  const quick = G.createCheck({ target, startedAt: 1000 });
  for (const i of [5, 20]) quick.toggle(i, { trusted: true, at: 1100 });
  assert.equal(quick.toggle(47, { trusted: true, at: 1000 + G.MIN_SOLVE_MS - 1 }), "too-fast");
  assert.equal(quick.toggle(47, { trusted: true, at: 9000 }), "too-fast", "a refused round stays refused");
});

test("index.html mounts one gate, sealed with the BioChain AI dev hub invite, and loads the module", () => {
  const html = readFileSync(new URL("../../index.html", import.meta.url), "utf8");
  const gates = [...html.matchAll(/<div\b[^>]*\bdata-devhub-gate\b[^>]*>/g)].map((m) => m[0]);
  assert.equal(gates.length, 1);
  const url = G.unseal(/\bdata-sealed="([^"]+)"/.exec(gates[0])?.[1]);
  assert.ok(url, "the sealed value holds a Discord invite");
  assert.equal(sha256(url), BIOCHAIN_INVITE_SHA256);
  assert.match(gates[0], /\bdata-hub="BioChain AI dev hub"/);
  assert.match(html, /<script type="module" src="src\/util\/devhub-gate\.js"><\/script>/);
});
