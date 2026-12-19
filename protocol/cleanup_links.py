#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Schism-Labs-AI. See NOTICE.
"""
Cleanup Links — the proof-of-cleanup ledger for BioChain AI (CLEANUP-LINK-1, draft).

One bag of trash, photographed and posted publicly on Instagram with the company's or
@ebayednoob_ai's account tagged, earns one Cleanup Link. Links are the "gas" a holder spends to
run seed-growth simulations on BioChain. The ledger (cleanup/ledger.json) records every Link
minted and every Link spent, as an append-only hash chain:

    leaf(e)  = SHA3-256(0x00 || canonical_json(e))
    e.prev   = leaf(previous entry)            (64 zeros for serial 1)
    root     = Merkle root over every leaf     (node = SHA3-256(0x01 || left || right),
                                               an odd node is carried up unchanged)

SHA3-256 is used rather than SHA-256 so the ledger sits on a hash family with no known
structural weakness and a large post-quantum margin (Grover's search only halves the 256-bit
preimage strength). The chain itself is hash-only, so nothing in it relies on RSA or elliptic
curves that a quantum computer would break. Signing the root with a post-quantum signature
(ML-DSA, FIPS 204) belongs to the genesis key ceremony and is not done here.

Three kinds of entry:

    mint   — `bags` Links to `holder` for one public post. Evidence is stored only as hashes:
             `post` = SHA3-256 of the Instagram media id, `image` = SHA3-256 of the image bytes,
             `dhash` = a 64-bit perceptual hash (catches the same photo cropped or re-posted).
             `review` says who counted the bags: "model" (a vision model, high confidence) or
             "human" (a maintainer). No image, URL or caption is stored. Minting happens only
             in the reviewed nightly pull request: it is the one way Links come into existence.
    bind   — ties an Instagram username to a BioChain AI identity and one of its signing keys.
             Two proofs: the key signs CLEANUP-BIND/1 (checked here, offline, by anyone), and
             the username posts the bind code as a comment on one of our posts (checked by the
             ingest against Instagram; `proof` keeps a hash of that comment's id). Binding again
             with a new key replaces the old one.
    spend  — `links` Links from `holder`, burned as gas for the biochain `biochain`. The holder's
             bound key must sign CLEANUP-SPEND/1 with the next `nonce` (1, 2, 3, … per holder),
             so a spend cannot be forged, replayed or moved to another biochain, and a holder can
             never spend more than they hold.

Signatures are the platform's own attestation/1 blocks (src/identity/signing-key.js signWithKey):
ECDSA P-256 over ATTEST/1|keyId|keyVector|SHA-256(content)|epochToken. The key's public x, y are
stored in the bind entry and its key id must be their fingerprint, so this file verifies every
signature with no network and no registry. P-256 is not post-quantum: the chain stays
hash-only, and the signatures can move to ML-DSA once the platform's keys do.

Each entry carries a 64-bit SHDCCP-EINSTEIN-1 tile (Form 2 CRT core = serial, stream_slot = 4
mint, 5 spend, 6 bind, the codes after the Founder Link tiers). The tile is a routing label;
the SHA3 chain and root authenticate.

A Cleanup Link is a utility credit inside BioChain AI. It is not money, a share, or an
investment, and this draft makes no promise that it can be sold or exchanged. See
cleanup/README.md before changing that.

Pure standard library, deterministic. Usage:

    python3 cleanup_links.py                          # self-test (what CI runs)
    python3 cleanup_links.py verify   --ledger PATH
    python3 cleanup_links.py balances --ledger PATH
    python3 cleanup_links.py mint     --ledger PATH --handle someone --bags 2 --media-id 1789...
                                      --image-sha3 HEX [--dhash HEX] --posted YYYY-MM-DD
                                      --tagged ebayednoob_ai [--review human] [--date YYYY-MM-DD]
    python3 cleanup_links.py apply    --ledger PATH --request REQUEST.json [--proof COMMENT_ID]
                                      (a signed bind or spend request from the console)
"""

import argparse
import datetime as _dt
import hashlib
import json
import re
import sys

SPEC = "CLEANUP-LINK-1"
CHAIN_ID = "biochain-validation-1"
ZERO = "0" * 64

MAX_BAGS_PER_POST = 10          # a post claiming more goes to a human, and still caps here
MAX_LINKS_PER_HOLDER_DAY = 20   # per posting date, across every post by one holder
DHASH_NEAR = 6                  # Hamming distance at or under which two photos are "the same"

KIND_CODE = {"mint": 4, "spend": 5, "bind": 6}
REVIEWS = ("model", "human")

# Instagram usernames: letters, digits, '.', '_', at most 30, no leading/trailing '.', no '..'.
HANDLE_RE = re.compile(r"^(?!.*\.\.)(?!\.)[a-z0-9._]{1,30}(?<!\.)$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
HEX16_RE = re.compile(r"^[0-9a-f]{16}$")
BIOCHAIN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
IDENTITY_RE = re.compile(r"^0x[0-9A-Fa-f]{16,128}$")
KEY_ID_RE = re.compile(r"^K-[0-9a-f]{24}$")
B64URL32_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
TOKEN_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
SIG_RE = re.compile(r"^[0-9a-f]{128}$")
MEDIA_ID_RE = re.compile(r"^[0-9]{1,32}$")

COMMON_KEYS = {"serial", "kind", "issued", "chain", "holder", "prev", "tile"}
MINT_KEYS = COMMON_KEYS | {"bags", "post", "image", "dhash", "posted", "tagged", "review"}
SPEND_KEYS = COMMON_KEYS | {"links", "biochain", "nonce", "key_id", "attestation"}
BIND_KEYS = COMMON_KEYS | {"identity_id", "key_id", "jwk_x", "jwk_y", "attestation", "proof"}
ATTEST_KEYS = {"key_vector", "epoch_token", "content_hash", "sig"}
KEYS_BY_KIND = {"mint": MINT_KEYS, "spend": SPEND_KEYS, "bind": BIND_KEYS}
LEDGER_KEYS = {"spec", "chain", "accounts", "entries", "root"}

# ─── SHDCCP-EINSTEIN-1 tile, Form 2 (prime-triplet CRT), as in founder_links.py ──────────
P1, P2, P3 = 881, 883, 887
CRT_M = P1 * P2 * P3
FORM_PRIME_TRIPLET_CRT = 2


def link_tile(serial, kind):
    if type(serial) is not int or not 1 <= serial < CRT_M:
        raise ValueError("serial out of range")
    core = ((serial % P1) << 20) | ((serial % P2) << 10) | (serial % P3)
    return "0x%016x" % (core | (KIND_CODE[kind] << 36) | (FORM_PRIME_TRIPLET_CRT << 40))


# ─── hashing ─────────────────────────────────────────────────────────────────
def sha3(data):
    return hashlib.sha3_256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def leaf_hash(entry):
    return sha3(b"\x00" + canonical(entry))


def merkle_root(leaves):
    if not leaves:
        return ZERO
    level = [bytes.fromhex(h) for h in leaves]
    while len(level) > 1:
        nxt = [hashlib.sha3_256(b"\x01" + level[i] + level[i + 1]).digest()
               for i in range(0, len(level) - 1, 2)]
        if len(level) % 2:
            nxt.append(level[-1])
        level = nxt
    return level[0].hex()


def post_ref(media_id):
    """The ledger's name for an Instagram post: a hash of its media id, never the URL."""
    media_id = str(media_id)
    if not MEDIA_ID_RE.match(media_id):
        raise ValueError("Instagram media ids are digits")
    return sha3(("%s|ig-media|%s" % (SPEC, media_id)).encode("ascii"))


def hamming(a_hex, b_hex):
    return bin(int(a_hex, 16) ^ int(b_hex, 16)).count("1")


def normalize_handle(handle):
    h = str(handle or "").strip().lstrip("@").lower()
    if not HANDLE_RE.match(h):
        raise ValueError("not a valid Instagram username: %r" % (handle,))
    return h


# ─── ECDSA P-256 verification (pure Python; public data only, so no constant-time concern) ──
_P = 2 ** 256 - 2 ** 224 + 2 ** 192 + 2 ** 96 - 1
_B = 0x5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b
_N = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551
_G = (0x6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296,
      0x4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5)


def _on_curve(pt):
    x, y = pt
    return 0 <= x < _P and 0 <= y < _P and (y * y - (x * x * x - 3 * x + _B)) % _P == 0


def _add(p1, p2):
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    (x1, y1), (x2, y2) = p1, p2
    if x1 == x2:
        if (y1 + y2) % _P == 0:
            return None
        lam = (3 * x1 * x1 - 3) * pow(2 * y1, -1, _P) % _P
    else:
        lam = (y2 - y1) * pow(x2 - x1, -1, _P) % _P
    x3 = (lam * lam - x1 - x2) % _P
    return x3, (lam * (x1 - x3) - y1) % _P


def _mul(k, pt):
    out = None
    while k:
        if k & 1:
            out = _add(out, pt)
        pt = _add(pt, pt)
        k >>= 1
    return out


def _b64url_int(s):
    import base64
    return int.from_bytes(base64.urlsafe_b64decode(s + "=" * (-len(s) % 4)), "big")


def p256_verify(jwk_x, jwk_y, message, sig_hex):
    """True when sig_hex (r ‖ s, 128 hex) is a valid ECDSA P-256 / SHA-256 signature of message.
    Accepts s and n − s, as crypto-core.js verifyPayload does."""
    if not (isinstance(sig_hex, str) and SIG_RE.match(sig_hex)):
        return False
    q = (_b64url_int(jwk_x), _b64url_int(jwk_y))
    if not _on_curve(q):
        return False
    r, s = int(sig_hex[:64], 16), int(sig_hex[64:], 16)
    if not (1 <= r < _N and 1 <= s < _N):
        return False
    e = int.from_bytes(hashlib.sha256(message).digest(), "big")
    w = pow(s, -1, _N)
    pt = _add(_mul(e * w % _N, _G), _mul(r * w % _N, q))
    return pt is not None and pt[0] % _N == r


def key_id_of(jwk_x, jwk_y):
    """crypto-core.js keyIdFromPublic: "K-" + the first 24 hex of SHA-256("x|y")."""
    return "K-" + hashlib.sha256(("%s|%s" % (jwk_x, jwk_y)).encode("ascii")).hexdigest()[:24]


def attest_payload(key_id, att):
    return "ATTEST/1|%s|%s|%s|%s" % (key_id, att["key_vector"], att["content_hash"], att["epoch_token"])


def check_attestation(jwk_x, jwk_y, key_id, att, content):
    """Raise ValueError unless `att` is key_id's signature over exactly `content`."""
    if not isinstance(att, dict) or set(att) != ATTEST_KEYS:
        raise ValueError("attestation must have exactly %s" % sorted(ATTEST_KEYS))
    if not (isinstance(att["key_vector"], str) and TOKEN_RE.match(att["key_vector"])
            and isinstance(att["epoch_token"], str) and TOKEN_RE.match(att["epoch_token"])):
        raise ValueError("bad key vector or epoch token")
    if att["content_hash"] != hashlib.sha256(content.encode("utf-8")).hexdigest():
        raise ValueError("the signature is for different content")
    if not p256_verify(jwk_x, jwk_y, attest_payload(key_id, att).encode("utf-8"), att["sig"]):
        raise ValueError("signature does not verify")


def bind_content(holder, identity_id, key_id):
    return "CLEANUP-BIND/1|%s|%s|%s|%s" % (CHAIN_ID, holder, identity_id, key_id)


def bind_code(holder, identity_id, key_id):
    """What the holder comments on one of our posts to prove they control the username.
    SHA-256, not SHA3, so the browser (WebCrypto has no SHA3) shows the same code."""
    return "BIOCHAIN-" + hashlib.sha256(bind_content(holder, identity_id, key_id).encode("utf-8")).hexdigest()[:10].upper()


def spend_content(holder, links, biochain, nonce):
    return "CLEANUP-SPEND/1|%s|%s|%d|%s|%d" % (CHAIN_ID, holder, links, biochain, nonce)


# ─── ledger ──────────────────────────────────────────────────────────────────
def empty_ledger(accounts=("ebayednoob_ai",)):
    accts = sorted({normalize_handle(a) for a in accounts})
    return {"spec": SPEC, "chain": CHAIN_ID, "accounts": accts, "entries": [], "root": ZERO}


def _date(value, what):
    if not isinstance(value, str) or not DATE_RE.match(value):
        raise ValueError("%s must be YYYY-MM-DD" % what)
    _dt.date.fromisoformat(value)
    return value


def _append(ledger, entry):
    entries = ledger["entries"]
    entry["serial"] = len(entries) + 1
    entry["chain"] = CHAIN_ID
    entry["prev"] = leaf_hash(entries[-1]) if entries else ZERO
    entry["tile"] = link_tile(entry["serial"], entry["kind"])
    candidate = dict(ledger, entries=entries + [entry])
    candidate["root"] = merkle_root([leaf_hash(e) for e in candidate["entries"]])
    verify_ledger(candidate)          # refuses before anything changes
    entries.append(entry)
    ledger["root"] = candidate["root"]
    return entry


def near_duplicate(ledger, dhash_hex):
    """The serial of an earlier mint whose photo is perceptually the same, or None."""
    if dhash_hex is None:
        return None
    for e in ledger["entries"]:
        if e["kind"] == "mint" and e["dhash"] is not None and hamming(e["dhash"], dhash_hex) <= DHASH_NEAR:
            return e["serial"]
    return None


def mint(ledger, handle, bags, media_id, image_sha3, posted, tagged, review="human",
         dhash=None, issued=None):
    """Mint `bags` Links to `handle` for one post (in place). Returns the entry."""
    verify_ledger(ledger)
    if dhash is not None:
        dup = near_duplicate(ledger, dhash)
        if dup is not None:
            raise ValueError("this photo looks the same as the one in entry %d" % dup)
    entry = {
        "kind": "mint",
        "issued": _date(issued or _dt.date.today().isoformat(), "issued date"),
        "holder": normalize_handle(handle),
        "bags": bags,
        "post": post_ref(media_id),
        "image": image_sha3,
        "dhash": dhash,
        "posted": _date(posted, "posted date"),
        "tagged": normalize_handle(tagged),
        "review": review,
    }
    return _append(ledger, entry)


def bindings(ledger):
    """{holder: the bind entry in force} — a later bind for the same holder replaces an earlier one."""
    return {e["holder"]: e for e in ledger["entries"] if e["kind"] == "bind"}


def next_nonce(ledger, handle):
    h = normalize_handle(handle)
    return 1 + sum(1 for e in ledger["entries"] if e["kind"] == "spend" and e["holder"] == h)


def _attestation_from(block):
    """The four fields the ledger keeps from a signWithKey attestation/1 block (never ownerUid)."""
    if not isinstance(block, dict) or block.get("format") != "attestation/1":
        raise ValueError("attestation must be an attestation/1 block from signWithKey")
    return {"key_vector": block.get("keyVector"), "epoch_token": block.get("epochToken"),
            "content_hash": block.get("contentHash"), "sig": block.get("sig")}


def bind(ledger, handle, identity_id, jwk, attestation, comment_id, issued=None):
    """Bind `handle` to a BioChain identity's signing key (in place). `comment_id` is the
    Instagram comment, made by `handle`, that carried the bind code; only its hash is kept."""
    verify_ledger(ledger)
    if not isinstance(jwk, dict) or jwk.get("kty") != "EC" or jwk.get("crv") != "P-256":
        raise ValueError("the public key must be a P-256 JWK")
    x, y = jwk.get("x"), jwk.get("y")
    entry = {
        "kind": "bind",
        "issued": _date(issued or _dt.date.today().isoformat(), "issued date"),
        "holder": normalize_handle(handle),
        "identity_id": identity_id,
        "key_id": key_id_of(x, y) if isinstance(x, str) and isinstance(y, str) else None,
        "jwk_x": x,
        "jwk_y": y,
        "attestation": _attestation_from(attestation),
        "proof": {"kind": "ig-comment", "ref": sha3(("%s|ig-comment|%s" % (SPEC, comment_id)).encode("utf-8"))},
    }
    if attestation.get("keyId") != entry["key_id"]:
        raise ValueError("the attestation was made by a different key")
    return _append(ledger, entry)


def spend(ledger, handle, links, biochain, nonce, attestation, issued=None):
    """Burn `links` of `handle`'s Links as gas for `biochain` (in place). The holder's bound key
    must have signed spend_content(handle, links, biochain, nonce). Returns the entry."""
    verify_ledger(ledger)
    h = normalize_handle(handle)
    bound = bindings(ledger).get(h)
    if bound is None:
        raise ValueError("@%s has not bound a BioChain identity yet" % h)
    entry = {
        "kind": "spend",
        "issued": _date(issued or _dt.date.today().isoformat(), "issued date"),
        "holder": h,
        "links": links,
        "biochain": biochain,
        "nonce": nonce,
        "key_id": attestation.get("keyId") if isinstance(attestation, dict) else None,
        "attestation": _attestation_from(attestation),
    }
    return _append(ledger, entry)


def apply_request(ledger, request, comment_id=None, issued=None):
    """Apply a signed request made in the console: {"kind": "bind" | "spend", ...}."""
    if not isinstance(request, dict) or request.get("spec") != SPEC + "/request":
        raise ValueError("not a %s/request" % SPEC)
    if request.get("kind") == "bind":
        if not comment_id:
            raise ValueError("a bind needs the Instagram comment that carried its code")
        return bind(ledger, request.get("holder"), request.get("identity_id"), request.get("jwk"),
                    request.get("attestation"), comment_id, issued)
    if request.get("kind") == "spend":
        return spend(ledger, request.get("holder"), request.get("links"), request.get("biochain"),
                     request.get("nonce"), request.get("attestation"), issued)
    raise ValueError("request kind must be bind or spend")


def balances(ledger):
    """{holder: {"minted", "spent", "balance"}} in holder order."""
    out = {}
    for e in ledger["entries"]:
        if e["kind"] == "bind":
            continue
        b = out.setdefault(e["holder"], {"minted": 0, "spent": 0, "balance": 0})
        if e["kind"] == "mint":
            b["minted"] += e["bags"]
            b["balance"] += e["bags"]
        elif e["kind"] == "spend":
            b["spent"] += e["links"]
            b["balance"] -= e["links"]
    return dict(sorted(out.items()))


def total_supply(ledger):
    return sum(e["bags"] for e in ledger["entries"] if e["kind"] == "mint")


def verify_ledger(led):
    """Raise ValueError at the first problem; return the number of entries when all is well."""
    if not isinstance(led, dict) or set(led) != LEDGER_KEYS:
        raise ValueError("ledger must have exactly the keys %s" % sorted(LEDGER_KEYS))
    if led["spec"] != SPEC or led["chain"] != CHAIN_ID:
        raise ValueError("wrong spec or chain id")
    accts = led["accounts"]
    if (not isinstance(accts, list) or not accts or accts != sorted(set(accts))
            or any(not isinstance(a, str) or not HANDLE_RE.match(a) for a in accts)):
        raise ValueError("accounts must be a sorted, non-empty list of Instagram usernames")
    entries = led["entries"]
    if not isinstance(entries, list):
        raise ValueError("entries must be a list")
    prev, posts, images, held, per_day, bound, nonces = ZERO, set(), set(), {}, {}, {}, {}
    for i, e in enumerate(entries, 1):
        where = "entry %d: " % i
        kind = e.get("kind") if isinstance(e, dict) else None
        keys = KEYS_BY_KIND.get(kind)
        if keys is None or set(e) != keys:
            raise ValueError(where + "must be a mint, bind or spend entry with exactly its keys")
        if type(e["serial"]) is not int or e["serial"] != i:
            raise ValueError(where + "serials must run 1, 2, 3, … with no gaps")
        _date(e["issued"], where + "issued")
        if e["chain"] != CHAIN_ID:
            raise ValueError(where + "wrong chain id")
        if not isinstance(e["holder"], str) or not HANDLE_RE.match(e["holder"]):
            raise ValueError(where + "holder must be a lower-case Instagram username")
        holder = e["holder"]
        if kind == "mint":
            if type(e["bags"]) is not int or not 1 <= e["bags"] <= MAX_BAGS_PER_POST:
                raise ValueError(where + "bags must be 1 to %d" % MAX_BAGS_PER_POST)
            for field in ("post", "image"):
                if not isinstance(e[field], str) or not HEX64_RE.match(e[field]):
                    raise ValueError(where + "%s must be a SHA3-256 hex digest" % field)
            if e["post"] in posts:
                raise ValueError(where + "this post already minted Links")
            if e["image"] in images:
                raise ValueError(where + "this exact image already minted Links")
            posts.add(e["post"])
            images.add(e["image"])
            if e["dhash"] is not None and (not isinstance(e["dhash"], str) or not HEX16_RE.match(e["dhash"])):
                raise ValueError(where + "dhash must be 16 hex digits or null")
            _date(e["posted"], where + "posted")
            if e["posted"] > e["issued"]:
                raise ValueError(where + "posted after it was issued")
            if e["tagged"] not in accts:
                raise ValueError(where + "tagged must be one of the ledger's accounts")
            if holder in accts:
                raise ValueError(where + "the program's own accounts cannot mint Links")
            if e["review"] not in REVIEWS:
                raise ValueError(where + "review must be model or human")
            day = (holder, e["posted"])
            per_day[day] = per_day.get(day, 0) + e["bags"]
            if per_day[day] > MAX_LINKS_PER_HOLDER_DAY:
                raise ValueError(where + "more than %d Links for one holder on one day" % MAX_LINKS_PER_HOLDER_DAY)
            held[holder] = held.get(holder, 0) + e["bags"]
        elif kind == "bind":
            if holder in accts:
                raise ValueError(where + "the program's own accounts cannot bind")
            if not isinstance(e["identity_id"], str) or not IDENTITY_RE.match(e["identity_id"]):
                raise ValueError(where + "bad identity id")
            if not all(isinstance(e[f], str) and B64URL32_RE.match(e[f]) for f in ("jwk_x", "jwk_y")):
                raise ValueError(where + "jwk_x and jwk_y must be 32-byte base64url values")
            if e["key_id"] != key_id_of(e["jwk_x"], e["jwk_y"]):
                raise ValueError(where + "key_id is not the fingerprint of the public key")
            p = e["proof"]
            if not (isinstance(p, dict) and set(p) == {"kind", "ref"} and p["kind"] == "ig-comment"
                    and isinstance(p["ref"], str) and HEX64_RE.match(p["ref"])):
                raise ValueError(where + "proof must be an ig-comment hash")
            try:
                check_attestation(e["jwk_x"], e["jwk_y"], e["key_id"], e["attestation"],
                                  bind_content(holder, e["identity_id"], e["key_id"]))
            except ValueError as exc:
                raise ValueError(where + "bind " + str(exc))
            bound[holder] = e
        else:
            if type(e["links"]) is not int or e["links"] < 1:
                raise ValueError(where + "links must be a positive whole number")
            if not isinstance(e["biochain"], str) or not BIOCHAIN_RE.match(e["biochain"]):
                raise ValueError(where + "biochain must be a biochain id")
            if holder not in bound:
                raise ValueError(where + "the holder has not bound a key")
            if e["key_id"] != bound[holder]["key_id"]:
                raise ValueError(where + "signed by a key that is not the holder's bound key")
            if type(e["nonce"]) is not int or e["nonce"] != nonces.get(holder, 0) + 1:
                raise ValueError(where + "nonce must be the holder's next spend number (replay?)")
            nonces[holder] = e["nonce"]
            try:
                check_attestation(bound[holder]["jwk_x"], bound[holder]["jwk_y"], e["key_id"], e["attestation"],
                                  spend_content(holder, e["links"], e["biochain"], e["nonce"]))
            except ValueError as exc:
                raise ValueError(where + "spend " + str(exc))
            if held.get(holder, 0) < e["links"]:
                raise ValueError(where + "spends more Links than the holder has")
            held[holder] -= e["links"]
        if e["prev"] != prev:
            raise ValueError(where + "prev does not match the previous entry (history was changed)")
        if e["tile"] != link_tile(i, kind):
            raise ValueError(where + "tile does not match serial and kind")
        prev = leaf_hash(e)
    if led["root"] != merkle_root([leaf_hash(e) for e in entries]):
        raise ValueError("root does not match the entries")
    return len(entries)


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(path, led):
    verify_ledger(led)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(led, f, indent=2, ensure_ascii=False)
        f.write("\n")


# ─── self-test ───────────────────────────────────────────────────────────────
def main():
    results = []

    def check(name, ok, detail=""):
        results.append((name, bool(ok)))
        print("  %s %s%s" % ("✓" if ok else "✗", name, (" — " + detail) if detail else ""))

    def raises(fn):
        try:
            fn()
        except (ValueError, KeyError, TypeError):
            return True
        return False

    def img(n):
        return sha3(b"image-%d" % n)

    import base64

    def b64(v):
        return base64.urlsafe_b64encode(v.to_bytes(32, "big")).rstrip(b"=").decode("ascii")

    class TestKey:
        """A fixed test key that signs the way signWithKey does (test only: fixed nonce k)."""
        def __init__(self, d):
            self.d = d
            qx, qy = _mul(d, _G)
            self.jwk = {"kty": "EC", "crv": "P-256", "x": b64(qx), "y": b64(qy)}
            self.key_id = key_id_of(self.jwk["x"], self.jwk["y"])
            self.k = d * 7 + 11

        def attest(self, content):
            att = {"key_vector": "B9B7338D436EDDA2", "epoch_token": "EPOCH.163000",
                   "content_hash": hashlib.sha256(content.encode("utf-8")).hexdigest()}
            msg = attest_payload(self.key_id, dict(att, sig="")).encode("utf-8")
            e = int.from_bytes(hashlib.sha256(msg).digest(), "big")
            self.k += 1
            r = _mul(self.k, _G)[0] % _N
            sig = pow(self.k, -1, _N) * (e + r * self.d) % _N
            return {"format": "attestation/1", "keyId": self.key_id, "identityId": "0x00", "ownerUid": "uid-secret",
                    "keyVector": att["key_vector"], "epochToken": att["epoch_token"],
                    "contentHash": att["content_hash"], "sig": "%064x%064x" % (r, min(sig, _N - sig)),
                    "signedAt": "2026-12-20T00:00:00Z"}

    alice_id = "0x1D2C3B4A59687F0E"
    alice, mallory = TestKey(0xA11CE), TestKey(0xBAD)

    def bind_req(key, handle, ident=alice_id):
        return {"spec": SPEC + "/request", "kind": "bind", "holder": handle, "identity_id": ident,
                "jwk": key.jwk, "attestation": key.attest(bind_content(handle, ident, key.key_id))}

    def spend_req(key, handle, links, chain, nonce):
        return {"spec": SPEC + "/request", "kind": "spend", "holder": handle, "links": links,
                "biochain": chain, "nonce": nonce, "attestation": key.attest(spend_content(handle, links, chain, nonce))}

    print("CLEANUP-LINK-1 self-test")
    led = empty_ledger(["ebayednoob_ai", "mycelic.labs"])
    check("empty ledger verifies", verify_ledger(led) == 0)
    m1 = mint(led, "@Green.Hands", 3, "17841400000000001", img(1), "2026-12-18", "ebayednoob_ai",
              review="model", dhash="f0e1d2c3b4a59687", issued="2026-12-19")
    m2 = mint(led, "river_crew", 1, "17841400000000002", img(2), "2026-12-18", "mycelic.labs",
              dhash="0123456789abcdef", issued="2026-12-19")
    b1 = apply_request(led, bind_req(alice, "green.hands"), comment_id="18000000000000001", issued="2026-12-20")
    s1 = apply_request(led, spend_req(alice, "green.hands", 2, "BC-seed-0001", 1), issued="2026-12-20")
    check("two mints, a bind and a signed spend append and verify", verify_ledger(led) == 4,
          "root %s…" % led["root"][:16])
    check("handles are normalized (@, case)", m1["holder"] == "green.hands")
    check("chain: entry 1 prev is zero, entry 2 prev is leaf(1)",
          m1["prev"] == ZERO and m2["prev"] == leaf_hash(m1) and s1["prev"] == leaf_hash(b1))
    check("1 bag = 1 Link: supply 4, balances 1 + 1",
          total_supply(led) == 4 and balances(led) == {
              "green.hands": {"minted": 3, "spent": 2, "balance": 1},
              "river_crew": {"minted": 1, "spent": 0, "balance": 1}})
    check("no URL or media id is stored, only hashes",
          "17841400000000001" not in json.dumps(led) and m1["post"] == post_ref(17841400000000001))
    check("the bind keeps the key and a comment hash, never the Firebase uid or comment id",
          b1["key_id"] == alice.key_id and "uid-secret" not in json.dumps(led) and "18000000000000001" not in json.dumps(led))
    check("bind code is stable and short", bind_code("green.hands", alice_id, alice.key_id).startswith("BIOCHAIN-")
          and len(bind_code("green.hands", alice_id, alice.key_id)) == 19)
    check("interop: the crypto-core.js golden signature verifies here, high-S and low-S",
          all(p256_verify("_uQ2wcAMew4TEOUDVLGy6W8sJxpw3vx4CP4Wk3c5JL0", "4mykQkfhyuqvjUryKm35gtjvFFTDo_nH4nLqkd4vmuk",
                          b"ATTEST/1|K-00a569f694f7c38e6432e9f8|B9B7338D436EDDA2|cae1ce26344c1c20a5c3ac8069bf7b65cf37bae97cf0e15dd80e6f4daf2bb526|EPOCH.163000",
                          sig) for sig in (
              "b89bae7725b81b09ea96ef67ce2e146e4362c5be5bd5f79af5379cf4d87756cfbdba7343a1b53896c158e321f36352c6cdfd70b93cbde924f0d2ab56b9862bc3",
              "b89bae7725b81b09ea96ef67ce2e146e4362c5be5bd5f79af5379cf4d87756cf42458cbb5e4ac76a3ea71cde0c9cad38eee989f46a59b56002e71f6c42dcf98e"))
          and key_id_of("_uQ2wcAMew4TEOUDVLGy6W8sJxpw3vx4CP4Wk3c5JL0", "4mykQkfhyuqvjUryKm35gtjvFFTDo_nH4nLqkd4vmuk")
          == "K-00a569f694f7c38e6432e9f8")
    check("tiles: Form 2, kind code 4 (mint) / 5 (spend)",
          (int(m1["tile"], 16) >> 36) & 15 == 4 and (int(s1["tile"], 16) >> 36) & 15 == 5
          and (int(m1["tile"], 16) >> 40) & 15 == 2, ", ".join(e["tile"] for e in led["entries"]))

    def refused(fn):
        snapshot = json.dumps(led)
        bad = raises(fn)
        return bad and json.dumps(led) == snapshot     # a refusal leaves the ledger unchanged

    check("the same post cannot mint twice",
          refused(lambda: mint(led, "other", 1, "17841400000000001", img(9), "2026-12-18", "ebayednoob_ai")))
    check("the same image bytes cannot mint twice",
          refused(lambda: mint(led, "other", 1, "17841400000000009", img(1), "2026-12-18", "ebayednoob_ai")))
    check("a near-identical photo (dhash within 6 bits) is refused",
          refused(lambda: mint(led, "other", 1, "17841400000000010", img(10), "2026-12-18",
                               "ebayednoob_ai", dhash="f0e1d2c3b4a59686")))
    check("0 bags, 11 bags and a fractional count are refused",
          refused(lambda: mint(led, "a", 0, "1", img(11), "2026-12-18", "ebayednoob_ai"))
          and refused(lambda: mint(led, "a", 11, "2", img(12), "2026-12-18", "ebayednoob_ai"))
          and refused(lambda: mint(led, "a", 1.5, "3", img(13), "2026-12-18", "ebayednoob_ai")))
    check("a post that tags neither account is refused",
          refused(lambda: mint(led, "a", 1, "4", img(14), "2026-12-18", "someone_else")))
    check("the program's own accounts cannot mint to themselves",
          refused(lambda: mint(led, "ebayednoob_ai", 1, "5", img(15), "2026-12-18", "mycelic.labs")))
    for n in range(4):
        mint(led, "busy.bee", 5, "60%d" % n, img(60 + n), "2026-12-18", "ebayednoob_ai", issued="2026-12-19")
    check("the daily cap allows 20 Links per holder per day and refuses the 21st",
          refused(lambda: mint(led, "busy.bee", 1, "699", img(699), "2026-12-18", "ebayednoob_ai"))
          and not raises(lambda: mint(json.loads(json.dumps(led)), "busy.bee", 1, "698", img(698),
                                      "2026-12-19", "ebayednoob_ai", issued="2026-12-19")))
    check("spending more than the balance is refused",
          refused(lambda: apply_request(led, spend_req(alice, "green.hands", 2, "BC-seed-0002", 2))))
    check("a holder who never bound a key cannot spend",
          refused(lambda: apply_request(led, spend_req(mallory, "river_crew", 1, "BC-x", 1))))
    check("replaying the signed spend (same nonce) is refused",
          refused(lambda: apply_request(led, spend_req(alice, "green.hands", 1, "BC-seed-0001", 1))))
    forged = spend_req(alice, "green.hands", 1, "BC-seed-0002", 2)
    forged["biochain"] = "BC-mallory"
    check("a signature moved to another biochain is refused", refused(lambda: apply_request(led, forged)))
    check("someone else's key cannot spend @green.hands's Links",
          refused(lambda: apply_request(led, dict(spend_req(mallory, "green.hands", 1, "BC-m", 2)))))
    check("a bind whose signature is for another username is refused",
          refused(lambda: apply_request(led, dict(bind_req(mallory, "river_crew"), holder="busy.bee"), "c1")))
    check("a bind with no Instagram comment proof is refused",
          refused(lambda: apply_request(led, bind_req(mallory, "river_crew"))))
    check("the program's own accounts cannot bind",
          refused(lambda: apply_request(led, bind_req(mallory, "ebayednoob_ai"), "c2")))
    check("a signed spend of 1 at nonce 2 is accepted",
          not raises(lambda: apply_request(json.loads(json.dumps(led)), spend_req(alice, "green.hands", 1, "BC-seed-0002", 2))))
    check("a post dated after its issue date is refused",
          refused(lambda: mint(led, "a", 1, "7", img(16), "2026-12-25", "ebayednoob_ai", issued="2026-12-19")))

    def tampered(mut):
        r = json.loads(json.dumps(led))
        mut(r)
        return raises(lambda: verify_ledger(r))

    check("raising an old mint's bag count breaks the chain",
          tampered(lambda r: r["entries"][1].update(bags=9)))
    check("deleting a spend (to restore a balance) breaks the chain",
          tampered(lambda r: r["entries"].pop(3)))
    check("swapping the bound key in an old bind breaks it",
          tampered(lambda r: r["entries"][2].update(jwk_x=mallory.jwk["x"], jwk_y=mallory.jwk["y"],
                                                   key_id=mallory.key_id)))
    check("reordering entries is rejected", tampered(lambda r: r["entries"].reverse()))
    check("an extra field (an email, a URL) is rejected",
          tampered(lambda r: r["entries"][0].update(url="https://instagram.com/p/x")))
    check("a wrong root is rejected", tampered(lambda r: r.update(root=ZERO)))
    check("bad usernames are rejected",
          all(raises(lambda h=h: normalize_handle(h)) for h in (".dot", "a..b", "x" * 31, "sp ace", "")))

    import os
    here = os.path.dirname(os.path.abspath(__file__))
    shipped = os.path.join(here, "..", "cleanup", "ledger.json")
    if os.path.exists(shipped):
        n = verify_ledger(load(shipped))
        check("cleanup/ledger.json verifies", True, "%d entr%s" % (n, "y" if n == 1 else "ies"))

    passed = sum(1 for _, ok in results if ok)
    print("\n  %d/%d cleanup-link checks passed" % (passed, len(results)))
    return passed == len(results)


# ─── command line ────────────────────────────────────────────────────────────
def cli(argv):
    if not argv:
        return 0 if main() else 1
    ap = argparse.ArgumentParser(prog="cleanup_links.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("verify", "balances"):
        sub.add_parser(name).add_argument("--ledger", required=True)
    m = sub.add_parser("mint")
    m.add_argument("--ledger", required=True)
    m.add_argument("--handle", required=True)
    m.add_argument("--bags", type=int, required=True)
    m.add_argument("--media-id", required=True)
    m.add_argument("--image-sha3", required=True)
    m.add_argument("--dhash")
    m.add_argument("--posted", required=True)
    m.add_argument("--tagged", required=True)
    m.add_argument("--review", default="human", choices=REVIEWS)
    m.add_argument("--date")
    q = sub.add_parser("apply")
    q.add_argument("--ledger", required=True)
    q.add_argument("--request", required=True, help="a signed bind or spend request (JSON file)")
    q.add_argument("--proof", help="for a bind: the id of the Instagram comment that carried the code")
    q.add_argument("--date")
    args = ap.parse_args(argv)
    try:
        led = load(args.ledger)
        if args.cmd == "verify":
            n = verify_ledger(led)
            print("ok: %d entr%s, %d Link(s) minted, root %s"
                  % (n, "y" if n == 1 else "ies", total_supply(led), led["root"]))
        elif args.cmd == "balances":
            verify_ledger(led)
            for holder, b in balances(led).items():
                print("@%-30s balance %5d   minted %5d   spent %5d" % (holder, b["balance"], b["minted"], b["spent"]))
        elif args.cmd == "mint":
            e = mint(led, args.handle, args.bags, args.media_id, args.image_sha3.lower(), args.posted,
                     args.tagged, args.review, args.dhash.lower() if args.dhash else None, args.date)
            save(args.ledger, led)
            print("entry %d: minted %d Link(s) to @%s, tile %s" % (e["serial"], e["bags"], e["holder"], e["tile"]))
        elif args.cmd == "apply":
            with open(args.request, encoding="utf-8") as f:
                e = apply_request(led, json.load(f), args.proof, args.date)
            save(args.ledger, led)
            print("entry %d: %s for @%s" % (e["serial"], e["kind"], e["holder"]))
    except (ValueError, KeyError, OSError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
