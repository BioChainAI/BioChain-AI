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

Two kinds of entry:

    mint   — `bags` Links to `holder` for one public post. Evidence is stored only as hashes:
             `post` = SHA3-256 of the Instagram media id, `image` = SHA3-256 of the image bytes,
             `dhash` = a 64-bit perceptual hash (catches the same photo cropped or re-posted).
             `review` says who counted the bags: "model" (a vision model, high confidence) or
             "human" (a maintainer). No image, URL or caption is stored.
    spend  — `links` Links from `holder`, used as gas for a simulation named in `purpose`.
             A holder can never spend more than they hold.

Each entry carries a 64-bit SHDCCP-EINSTEIN-1 tile (Form 2 CRT core = serial, stream_slot = 4
for mint, 5 for spend, the codes after the Founder Link tiers). The tile is a routing label;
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
    python3 cleanup_links.py spend    --ledger PATH --handle someone --links 3 --purpose sim-0001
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

KIND_CODE = {"mint": 4, "spend": 5}
REVIEWS = ("model", "human")

# Instagram usernames: letters, digits, '.', '_', at most 30, no leading/trailing '.', no '..'.
HANDLE_RE = re.compile(r"^(?!.*\.\.)(?!\.)[a-z0-9._]{1,30}(?<!\.)$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
HEX16_RE = re.compile(r"^[0-9a-f]{16}$")
PURPOSE_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
MEDIA_ID_RE = re.compile(r"^[0-9]{1,32}$")

COMMON_KEYS = {"serial", "kind", "issued", "chain", "holder", "prev", "tile"}
MINT_KEYS = COMMON_KEYS | {"bags", "post", "image", "dhash", "posted", "tagged", "review"}
SPEND_KEYS = COMMON_KEYS | {"links", "purpose"}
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


def spend(ledger, handle, links, purpose, issued=None):
    """Spend `links` of `handle`'s Links as simulation gas (in place). Returns the entry."""
    verify_ledger(ledger)
    entry = {
        "kind": "spend",
        "issued": _date(issued or _dt.date.today().isoformat(), "issued date"),
        "holder": normalize_handle(handle),
        "links": links,
        "purpose": purpose,
    }
    return _append(ledger, entry)


def balances(ledger):
    """{holder: {"minted", "spent", "balance"}} in holder order."""
    out = {}
    for e in ledger["entries"]:
        b = out.setdefault(e["holder"], {"minted": 0, "spent": 0, "balance": 0})
        if e["kind"] == "mint":
            b["minted"] += e["bags"]
            b["balance"] += e["bags"]
        else:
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
    prev, posts, images, held, per_day = ZERO, set(), set(), {}, {}
    for i, e in enumerate(entries, 1):
        where = "entry %d: " % i
        kind = e.get("kind") if isinstance(e, dict) else None
        keys = MINT_KEYS if kind == "mint" else SPEND_KEYS if kind == "spend" else None
        if keys is None or set(e) != keys:
            raise ValueError(where + "must be a mint or spend entry with exactly its keys")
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
        else:
            if type(e["links"]) is not int or e["links"] < 1:
                raise ValueError(where + "links must be a positive whole number")
            if not isinstance(e["purpose"], str) or not PURPOSE_RE.match(e["purpose"]):
                raise ValueError(where + "purpose must be a short lower-case simulation id")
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

    print("CLEANUP-LINK-1 self-test")
    led = empty_ledger(["ebayednoob_ai", "mycelic.labs"])
    check("empty ledger verifies", verify_ledger(led) == 0)
    m1 = mint(led, "@Green.Hands", 3, "17841400000000001", img(1), "2026-12-18", "ebayednoob_ai",
              review="model", dhash="f0e1d2c3b4a59687", issued="2026-12-19")
    m2 = mint(led, "river_crew", 1, "17841400000000002", img(2), "2026-12-18", "mycelic.labs",
              dhash="0123456789abcdef", issued="2026-12-19")
    s1 = spend(led, "green.hands", 2, "seed-sim-0001", issued="2026-12-20")
    check("two mints and a spend append and verify", verify_ledger(led) == 3, "root %s…" % led["root"][:16])
    check("handles are normalized (@, case)", m1["holder"] == "green.hands")
    check("chain: entry 1 prev is zero, entry 2 prev is leaf(1)",
          m1["prev"] == ZERO and m2["prev"] == leaf_hash(m1) and s1["prev"] == leaf_hash(m2))
    check("1 bag = 1 Link: supply 4, balances 1 + 1",
          total_supply(led) == 4 and balances(led) == {
              "green.hands": {"minted": 3, "spent": 2, "balance": 1},
              "river_crew": {"minted": 1, "spent": 0, "balance": 1}})
    check("no URL or media id is stored, only hashes",
          "17841400000000001" not in json.dumps(led) and m1["post"] == post_ref(17841400000000001))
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
          refused(lambda: spend(led, "river_crew", 2, "seed-sim-0002")))
    check("a holder with no Links cannot spend",
          refused(lambda: spend(led, "nobody", 1, "seed-sim-0003")))
    check("a post dated after its issue date is refused",
          refused(lambda: mint(led, "a", 1, "7", img(16), "2026-12-25", "ebayednoob_ai", issued="2026-12-19")))

    def tampered(mut):
        r = json.loads(json.dumps(led))
        mut(r)
        return raises(lambda: verify_ledger(r))

    check("raising an old mint's bag count breaks the chain",
          tampered(lambda r: r["entries"][1].update(bags=9)))
    check("deleting a spend (to restore a balance) breaks the chain",
          tampered(lambda r: r["entries"].pop(2)))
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
    s = sub.add_parser("spend")
    s.add_argument("--ledger", required=True)
    s.add_argument("--handle", required=True)
    s.add_argument("--links", type=int, required=True)
    s.add_argument("--purpose", required=True)
    s.add_argument("--date")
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
        elif args.cmd == "spend":
            e = spend(led, args.handle, args.links, args.purpose, args.date)
            save(args.ledger, led)
            print("entry %d: @%s spent %d Link(s) on %s" % (e["serial"], e["holder"], e["links"], e["purpose"]))
    except (ValueError, KeyError, OSError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
