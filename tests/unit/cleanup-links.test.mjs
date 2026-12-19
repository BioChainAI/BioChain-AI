// cleanup-links.js: the signed request strings match protocol/cleanup_links.py byte for byte.
import { test } from "node:test";
import assert from "node:assert/strict";
import * as CL from "../../src/biomesh/cleanup-links.js";
import * as CC from "../../src/identity/crypto-core.js";

const KEY = { kty: "EC", crv: "P-256", x: "_uQ2wcAMew4TEOUDVLGy6W8sJxpw3vx4CP4Wk3c5JL0", y: "4mykQkfhyuqvjUryKm35gtjvFFTDo_nH4nLqkd4vmuk", ext: true };
const KEY_ID = "K-00a569f694f7c38e6432e9f8";
const ID = "0x1D2C3B4A59687F0E";

test("content strings and bind code match the Python goldens", async () => {
  assert.equal(CL.bindContent("green.hands", ID, KEY_ID),
    "CLEANUP-BIND/1|biochain-validation-1|green.hands|0x1D2C3B4A59687F0E|K-00a569f694f7c38e6432e9f8");
  assert.equal(CL.spendContent("green.hands", 2, "BC-seed-0001", 1),
    "CLEANUP-SPEND/1|biochain-validation-1|green.hands|2|BC-seed-0001|1");
  assert.equal(await CL.bindCode("green.hands", ID, KEY_ID), "BIOCHAIN-8E6E199702");
});

test("usernames are normalized and bad ones refused", () => {
  assert.equal(CL.normalizeHandle(" @Green.Hands "), "green.hands");
  for (const bad of [".dot", "a..b", "x".repeat(31), "sp ace", ""]) assert.throws(() => CL.normalizeHandle(bad));
});

test("a bind request carries the key and signature but never the Firebase uid", async () => {
  const { publicJwk, privateJwk } = await CC.generateKeypair();
  const keyId = await CC.keyIdFromPublic(publicJwk);
  const sign = async (content) => {
    const contentHash = await CC.sha256Hex(content);
    const block = { format: "attestation/1", keyId, identityId: ID, ownerUid: "uid-secret", keyVector: "B9B7338D436EDDA2",
                    epochToken: "EPOCH.163000", contentHash, signedAt: "2026-12-20T00:00:00Z" };
    block.sig = await CC.signPayload(privateJwk, CC.attestationPayload(block));
    return block;
  };
  const { request, code } = await CL.makeBindRequest({ sign, holder: "@Green.Hands", identityId: ID, keyId, publicJwk });
  assert.equal(request.holder, "green.hands");
  assert.match(code, /^BIOCHAIN-[0-9A-F]{10}$/);
  assert.ok(!JSON.stringify(request).includes("uid-secret"));
  assert.equal(request.attestation.contentHash, await CC.sha256Hex(CL.bindContent("green.hands", ID, keyId)));
  await assert.rejects(CL.makeBindRequest({ sign, holder: "x", identityId: ID, keyId: KEY_ID, publicJwk }));
  const spend = await CL.makeSpendRequest({ sign, holder: "green.hands", links: 2, biochainId: "BC-seed-0001", nonce: 1 });
  assert.equal(spend.attestation.contentHash, await CC.sha256Hex(CL.spendContent("green.hands", 2, "BC-seed-0001", 1)));
  await assert.rejects(CL.makeSpendRequest({ sign, holder: "green.hands", links: 0, biochainId: "BC-1", nonce: 1 }));
});

test("holderState reads balance, next nonce and bound key from the ledger", () => {
  const ledger = { entries: [
    { kind: "mint", holder: "g.h", bags: 3 }, { kind: "bind", holder: "g.h", key_id: KEY_ID },
    { kind: "spend", holder: "g.h", links: 2 }, { kind: "mint", holder: "other", bags: 9 },
  ] };
  assert.deepEqual(CL.holderState(ledger, "G.H"),
    { holder: "g.h", minted: 3, spent: 2, balance: 1, nextNonce: 2, boundKeyId: KEY_ID });
});
