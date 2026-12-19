// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Schism-Labs-AI. See NOTICE.
/**
 * Cleanup Links — the browser half of CLEANUP-LINK-1 (protocol/cleanup_links.py is the other).
 *
 * Links are minted only by the reviewed nightly run (1 tagged bag of trash = 1 Link). A holder
 * uses them in two signed steps, both made here with the holder's own signing key:
 *
 *  • BIND  — tie an Instagram username to this BioChain AI identity and key. The request is
 *            signed, and the page shows a bind code the holder comments on one of our posts,
 *            which proves they control the username.
 *  • SPEND — burn N Links as gas for one biochain. The request names the biochain and the
 *            holder's next spend number (nonce), so it cannot be replayed or moved.
 *
 * Requests are plain JSON. The holder submits one through the "Cleanup Links request" issue form;
 * the workflow verifies it and opens a pull request that appends it to cleanup/ledger.json.
 * The content strings must match protocol/cleanup_links.py byte for byte (tests pin them).
 */
import * as CC from "../identity/crypto-core.js";

export const SPEC = "CLEANUP-LINK-1";
export const CHAIN_ID = "biochain-validation-1";
const HANDLE_RE = /^(?!.*\.\.)(?!\.)[a-z0-9._]{1,30}(?<!\.)$/;
const BIOCHAIN_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/;

export function normalizeHandle(handle) {
  const h = String(handle ?? "").trim().replace(/^@+/, "").toLowerCase();
  if (!HANDLE_RE.test(h)) throw new Error(`Not a valid Instagram username: ${handle}`);
  return h;
}

export const bindContent = (holder, identityId, keyId) =>
  ["CLEANUP-BIND/1", CHAIN_ID, holder, identityId, keyId].join("|");

export const spendContent = (holder, links, biochainId, nonce) =>
  ["CLEANUP-SPEND/1", CHAIN_ID, holder, String(links), biochainId, String(nonce)].join("|");

/** The code the holder comments on one of our Instagram posts. */
export async function bindCode(holder, identityId, keyId) {
  return "BIOCHAIN-" + (await CC.sha256Hex(bindContent(holder, identityId, keyId))).slice(0, 10).toUpperCase();
}

/**
 * Build a signed bind request. `sign(content)` must return an attestation/1 block for `keyId`,
 * e.g. (c) => signWithKey(uid, keyId, c) from src/identity/signing-key.js.
 * → { request, code }: submit `request`, and comment `code` on one of our posts.
 */
export async function makeBindRequest({ sign, holder, identityId, keyId, publicJwk }) {
  const h = normalizeHandle(holder);
  if (!publicJwk || publicJwk.kty !== "EC" || publicJwk.crv !== "P-256") throw new Error("A P-256 public key is required.");
  if ((await CC.keyIdFromPublic(publicJwk)) !== keyId) throw new Error("The public key does not match this key id.");
  const attestation = await sign(bindContent(h, identityId, keyId));
  return {
    request: { spec: SPEC + "/request", kind: "bind", holder: h, identity_id: identityId,
               jwk: { kty: "EC", crv: "P-256", x: publicJwk.x, y: publicJwk.y }, attestation: stripUid(attestation) },
    code: await bindCode(h, identityId, keyId),
  };
}

/** Build a signed spend request: burn `links` Links as gas for `biochainId`. */
export async function makeSpendRequest({ sign, holder, links, biochainId, nonce }) {
  const h = normalizeHandle(holder);
  if (!Number.isInteger(links) || links < 1) throw new Error("Spend a whole number of Links, at least 1.");
  if (!Number.isInteger(nonce) || nonce < 1) throw new Error("The nonce is your next spend number: 1, 2, 3, …");
  if (!BIOCHAIN_RE.test(String(biochainId))) throw new Error("Not a biochain id.");
  const attestation = await sign(spendContent(h, links, biochainId, nonce));
  return { spec: SPEC + "/request", kind: "spend", holder: h, links, biochain: biochainId, nonce,
           attestation: stripUid(attestation) };
}

/** The ledger is public: the Firebase uid never leaves the browser in a request. */
function stripUid({ ownerUid, ...rest }) {
  return rest;
}

/** Balance and next nonce for a holder, from the published ledger JSON (read-only). */
export function holderState(ledger, holder) {
  const h = normalizeHandle(holder);
  let minted = 0, spent = 0, spends = 0, boundKeyId = null;
  for (const e of ledger.entries || []) {
    if (e.holder !== h) continue;
    if (e.kind === "mint") minted += e.bags;
    else if (e.kind === "spend") { spent += e.links; spends += 1; }
    else if (e.kind === "bind") boundKeyId = e.key_id;
  }
  return { holder: h, minted, spent, balance: minted - spent, nextNonce: spends + 1, boundKeyId };
}
