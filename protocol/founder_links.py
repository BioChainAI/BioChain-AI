#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Schism-Labs-AI. See NOTICE.
"""
Founder Links — the donor registry for the first validation biochain (FOUNDER-LINK-1, draft).

A Founder Link is a thank-you record. It says that a supporter donated at a given tier and was
given serial number N on the first validation biochain. It is NOT a coin, token, share, vote,
allocation or claim on any future asset, and it cannot be transferred or sold. It never confers
a platform role: roles come only from roleGrants (src/identity/access-control.js), and nothing
here touches them.

The registry (founders/registry.json) is an append-only hash chain:

    leaf(e)  = SHA-256(0x00 || canonical_json(e))
    e.prev   = leaf(previous entry)            (64 zeros for serial 1)
    root     = Merkle root over every leaf     (node = SHA-256(0x01 || left || right),
                                               an odd node is carried up unchanged)

so rewriting or reordering an old entry breaks every later `prev` and the root. Each entry
carries a 64-bit tile on the SHDCCP-EINSTEIN-2 fixed fields (BioChainAI/SHD-CCP-core
spec/shdccp_einstein_v2.json, Form ID at bits 60-63): Form 2, prime-triplet CRT core = the serial, stream_slot = the
tier code, every other field 0. The tile is a routing label, like a verse reference
tile; the SHA-256 chain and root are what authenticate.

What is stored: serial, tier, date, chain id, the holder (a public GitHub handle, or a salted
commitment to it for private supporters), an optional display name, an optional BioChain-AI
identity id bound later, the donation route, prev, tile. Never an amount, email, address or
payment reference — the schema rejects unknown keys so they cannot slip in.

Pure standard library, deterministic. Usage:

    python3 founder_links.py                         # self-test (what CI runs)
    python3 founder_links.py verify  --registry PATH
    python3 founder_links.py add     --registry PATH --tier GOLD --handle octocat
                                     [--display-name NAME] [--private] [--source github-sponsors]
                                     [--date YYYY-MM-DD]
    python3 founder_links.py tier-for --usd 75
    python3 founder_links.py claim-from-event --registry PATH [--date YYYY-MM-DD]
                                     (GitHub Actions: reads $GITHUB_EVENT_PATH, an issues.labeled event)

`add --private` prints a one-time nonce to stderr. Send it to the supporter privately; with it
they can later prove the commitment is theirs. It is not stored anywhere.
"""

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import secrets
import sys

SPEC = "FOUNDER-LINK-1"
CHAIN_ID = "biochain-validation-1"
ZERO = "0" * 64

# code, name, minimum donation in whole US dollars, what the README calls it
TIERS = (
    (0, "FOUNDING", 10, "Founding Account Link"),
    (1, "SILVER", 50, "Silver Founder Link"),
    (2, "GOLD", 100, "Gold Founding Link"),
    (3, "LEGACY", 500, "Legacy Link"),
)
TIER_CODE = {name: code for code, name, _, _ in TIERS}
SOURCES = ("github-sponsors", "other")

HANDLE_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
ENTRY_KEYS = {"serial", "tier", "issued", "chain", "holder", "display_name", "identity_id",
              "source", "prev", "tile"}
REGISTRY_KEYS = {"spec", "chain", "entries", "root"}

# ─── SHDCCP-EINSTEIN-2 tile, Form 2 (prime-triplet CRT) ─────────────────────────
P1, P2, P3 = 881, 883, 887
CRT_M = P1 * P2 * P3                      # 690,017,701 serials
FORM_PRIME_TRIPLET_CRT = 2


def founder_tile(serial, tier):
    if type(serial) is not int or not 1 <= serial < CRT_M:
        raise ValueError("serial out of range")
    core = ((serial % P1) << 20) | ((serial % P2) << 10) | (serial % P3)
    return core | (TIER_CODE[tier] << 36) | (FORM_PRIME_TRIPLET_CRT << 60)


def tile_hex(serial, tier):
    return "0x%016x" % founder_tile(serial, tier)


def decode_tile(word):
    """(serial, tier) from a tile; raises on anything that is not a FOUNDER-LINK-1 tile."""
    if type(word) is not int or not 0 <= word < 1 << 64:
        raise ValueError("tile must be uint64")
    if word >> 60 != FORM_PRIME_TRIPLET_CRT:
        raise ValueError("not Form 2")
    if (word >> 40) & 0xFFFFF or (word >> 30) & 0x3F:     # step_index..cycle_step, scale and core bits 30-31
        raise ValueError("reserved tile bits set")
    code = (word >> 36) & 15
    if code >= len(TIERS):
        raise ValueError("unknown tier code")
    x, y, z = (word >> 20) & 1023, (word >> 10) & 1023, word & 1023
    if not (x < P1 and y < P2 and z < P3):
        raise ValueError("noncanonical residue")
    u2 = ((y - x) * pow(P1, -1, P2)) % P2
    u3 = ((((z - x) * pow(P1, -1, P3)) % P3 - u2) * pow(P2, -1, P3)) % P3
    return x + P1 * u2 + P1 * P2 * u3, TIERS[code][1]


# ─── hashing ─────────────────────────────────────────────────────────────────
def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def leaf_hash(entry):
    return hashlib.sha256(b"\x00" + canonical(entry)).hexdigest()


def merkle_root(leaves):
    if not leaves:
        return ZERO
    level = [bytes.fromhex(h) for h in leaves]
    while len(level) > 1:
        nxt = [hashlib.sha256(b"\x01" + level[i] + level[i + 1]).digest()
               for i in range(0, len(level) - 1, 2)]
        if len(level) % 2:
            nxt.append(level[-1])
        level = nxt
    return level[0].hex()


def commitment(handle, nonce_hex):
    msg = "%s|commit|%s|%s" % (SPEC, handle.lower(), nonce_hex)
    return hashlib.sha256(msg.encode("utf-8")).hexdigest()


# ─── tiers ───────────────────────────────────────────────────────────────────
def tier_for_usd(usd):
    """The highest tier whose minimum the donation meets, or None below $10."""
    if type(usd) not in (int, float) or usd != usd or usd < 0:
        raise ValueError("donation must be a non-negative number of dollars")
    best = None
    for _, name, minimum, _ in TIERS:
        if usd >= minimum:
            best = name
    return best


# ─── registry ────────────────────────────────────────────────────────────────
def empty_registry():
    return {"spec": SPEC, "chain": CHAIN_ID, "entries": [], "root": ZERO}


def _clean_display_name(name):
    if name is None:
        return None
    name = " ".join(str(name).split())
    if not name:
        return None
    if len(name) > 64 or any(not ch.isprintable() for ch in name):
        raise ValueError("display name must be at most 64 printable characters")
    return name


def new_entry(registry, tier, handle, display_name=None, private=False, source="github-sponsors",
              issued=None, nonce_hex=None):
    """Append one Founder Link to `registry` (in place). Returns (entry, nonce or None)."""
    verify_registry(registry)
    if tier not in TIER_CODE:
        raise ValueError("unknown tier: %r" % (tier,))
    if not isinstance(handle, str) or not HANDLE_RE.match(handle):
        raise ValueError("not a valid GitHub handle")
    if source not in SOURCES:
        raise ValueError("unknown source")
    issued = issued or _dt.date.today().isoformat()
    if not DATE_RE.match(issued):
        raise ValueError("date must be YYYY-MM-DD")
    _dt.date.fromisoformat(issued)
    entries = registry["entries"]
    nonce = None
    if private:
        nonce = nonce_hex or secrets.token_hex(16)
        holder = {"kind": "commitment", "sha256": commitment(handle, nonce)}
    else:
        holder = {"kind": "github", "handle": handle}
        if any(e["holder"].get("handle", "").lower() == handle.lower() for e in entries):
            raise ValueError("@%s already holds a Founder Link; upgrade it instead of adding one" % handle)
    serial = len(entries) + 1
    entry = {
        "serial": serial,
        "tier": tier,
        "issued": issued,
        "chain": CHAIN_ID,
        "holder": holder,
        "display_name": _clean_display_name(display_name),
        "identity_id": None,
        "source": source,
        "prev": leaf_hash(entries[-1]) if entries else ZERO,
        "tile": tile_hex(serial, tier),
    }
    entries.append(entry)
    registry["root"] = merkle_root([leaf_hash(e) for e in entries])
    verify_registry(registry)
    return entry, nonce


def verify_registry(reg):
    """Raise ValueError at the first problem; return the number of entries when all is well."""
    if not isinstance(reg, dict) or set(reg) != REGISTRY_KEYS:
        raise ValueError("registry must have exactly the keys %s" % sorted(REGISTRY_KEYS))
    if reg["spec"] != SPEC or reg["chain"] != CHAIN_ID:
        raise ValueError("wrong spec or chain id")
    entries = reg["entries"]
    if not isinstance(entries, list):
        raise ValueError("entries must be a list")
    prev, seen = ZERO, set()
    for i, e in enumerate(entries, 1):
        where = "entry %d: " % i
        if not isinstance(e, dict) or set(e) != ENTRY_KEYS:
            raise ValueError(where + "must have exactly the keys %s" % sorted(ENTRY_KEYS))
        if e["serial"] != i or type(e["serial"]) is not int:
            raise ValueError(where + "serials must run 1, 2, 3, … with no gaps")
        if e["tier"] not in TIER_CODE:
            raise ValueError(where + "unknown tier")
        if not isinstance(e["issued"], str) or not DATE_RE.match(e["issued"]):
            raise ValueError(where + "bad date")
        _dt.date.fromisoformat(e["issued"])
        if e["chain"] != CHAIN_ID:
            raise ValueError(where + "wrong chain id")
        h = e["holder"]
        if isinstance(h, dict) and set(h) == {"kind", "handle"} and h["kind"] == "github":
            if not isinstance(h["handle"], str) or not HANDLE_RE.match(h["handle"]):
                raise ValueError(where + "bad GitHub handle")
            key = "gh:" + h["handle"].lower()
        elif isinstance(h, dict) and set(h) == {"kind", "sha256"} and h["kind"] == "commitment":
            if not isinstance(h["sha256"], str) or not HEX64_RE.match(h["sha256"]):
                raise ValueError(where + "bad commitment")
            key = "c:" + h["sha256"]
        else:
            raise ValueError(where + "holder must be a GitHub handle or a commitment")
        if key in seen:
            raise ValueError(where + "holder already has a Founder Link")
        seen.add(key)
        if e["display_name"] is not None and _clean_display_name(e["display_name"]) != e["display_name"]:
            raise ValueError(where + "display name must be trimmed, printable, at most 64 characters")
        if e["identity_id"] is not None and (not isinstance(e["identity_id"], str) or not 0 < len(e["identity_id"]) <= 128):
            raise ValueError(where + "bad identity id")
        if e["source"] not in SOURCES:
            raise ValueError(where + "unknown source")
        if e["prev"] != prev:
            raise ValueError(where + "prev does not match the previous entry (history was changed)")
        if e["tile"] != tile_hex(i, e["tier"]):
            raise ValueError(where + "tile does not match serial and tier")
        prev = leaf_hash(e)
    if reg["root"] != merkle_root([leaf_hash(e) for e in entries]):
        raise ValueError("root does not match the entries")
    return len(entries)


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(path, reg):
    verify_registry(reg)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(reg, f, indent=2, ensure_ascii=False)
        f.write("\n")


# ─── GitHub issue form → claim ───────────────────────────────────────────────
FORM_DISPLAY = "Display name (optional)"
FORM_PUBLIC = "Public listing"
FORM_ROUTE = "How did you donate?"
TIER_LABELS = {"tier:" + name.lower(): name for _, name, _, _ in TIERS}


def parse_issue_form(body):
    """Issue forms render each field as '### Label' followed by its value."""
    fields, label, buf = {}, None, []
    for line in (body or "").replace("\r\n", "\n").split("\n"):
        if line.startswith("### "):
            if label is not None:
                fields[label] = "\n".join(buf).strip()
            label, buf = line[4:].strip(), []
        elif label is not None:
            buf.append(line)
    if label is not None:
        fields[label] = "\n".join(buf).strip()
    return {k: ("" if v == "_No response_" else v) for k, v in fields.items()}


def claim_from_issue(issue):
    """(handle, tier, display_name, source) from an issue a maintainer labelled.

    The handle is the issue's author, never a value typed in the form, so nobody can claim a link
    for someone else. The tier comes from the maintainer's tier:* label, never from the form."""
    labels = {l["name"] for l in issue.get("labels", [])}
    if "founder-claim" not in labels or "founder-verified" not in labels:
        raise ValueError("issue needs both the founder-claim and founder-verified labels")
    tiers = [TIER_LABELS[l] for l in labels if l in TIER_LABELS]
    if len(tiers) != 1:
        raise ValueError("add exactly one tier label: %s" % ", ".join(sorted(TIER_LABELS)))
    fields = parse_issue_form(issue.get("body"))
    public = "[x]" in fields.get(FORM_PUBLIC, "").lower()
    display = fields.get(FORM_DISPLAY) if public else None
    route = fields.get(FORM_ROUTE, "")
    source = "github-sponsors" if route.strip().lower().startswith("github sponsors") else "other"
    return issue["user"]["login"], tiers[0], display or None, source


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

    print("FOUNDER-LINK-1 self-test")
    check("tier boundaries $9 / $10 / $49 / $50 / $100 / $499 / $500 / $5000",
          [tier_for_usd(v) for v in (9, 10, 49, 50, 100, 499, 500, 5000)]
          == [None, "FOUNDING", "FOUNDING", "SILVER", "GOLD", "GOLD", "LEGACY", "LEGACY"])

    reg = empty_registry()
    check("empty registry verifies", verify_registry(reg) == 0)
    e1, _ = new_entry(reg, "FOUNDING", "alice", display_name="  Alice   A. ", issued="2026-12-15")
    e2, nonce = new_entry(reg, "GOLD", "bob", private=True, issued="2026-12-16", nonce_hex="ab" * 16)
    e3, _ = new_entry(reg, "LEGACY", "carol-x", issued="2026-12-17", source="other")
    check("three links append and verify", verify_registry(reg) == 3, "root %s…" % reg["root"][:16])
    check("display name is trimmed", e1["display_name"] == "Alice A.")
    check("chain: serial 1 prev is zero, serial 2 prev is leaf(1)",
          e1["prev"] == ZERO and e2["prev"] == leaf_hash(e1))
    check("private holder is a commitment the nonce reproduces, no handle stored",
          e2["holder"] == {"kind": "commitment", "sha256": commitment("Bob", nonce)}
          and "bob" not in json.dumps(e2))
    check("tile round-trips serial and tier",
          all(decode_tile(int(e["tile"], 16)) == (e["serial"], e["tier"]) for e in reg["entries"]),
          ", ".join(e["tile"] for e in reg["entries"]))
    check("serial 690,017,700 still encodes; 690,017,701 does not",
          decode_tile(founder_tile(CRT_M - 1, "SILVER")) == (CRT_M - 1, "SILVER")
          and raises(lambda: founder_tile(CRT_M, "SILVER")))
    check("the Form ID is the first hex digit, and an SHDCCP-EINSTEIN-1 tile is refused",
          tile_hex(1, "SILVER")[2] == "2"
          and all(raises(lambda b=b: decode_tile(founder_tile(1, "SILVER") | 1 << b)) for b in range(40, 60))
          and raises(lambda: decode_tile(0x0000000000100401 | FORM_PRIME_TRIPLET_CRT << 40)))

    def tampered(mut):
        r = json.loads(json.dumps(reg))
        mut(r)
        return raises(lambda: verify_registry(r))

    check("editing an old entry breaks the chain", tampered(lambda r: r["entries"][0].update(tier="LEGACY")))
    check("editing an old entry and fixing its tile still breaks prev",
          tampered(lambda r: r["entries"][0].update(tier="SILVER", tile=tile_hex(1, "SILVER"))))
    check("reordering entries is rejected", tampered(lambda r: r["entries"].reverse()))
    check("deleting the last entry without fixing root is rejected", tampered(lambda r: r["entries"].pop()))
    check("an amount or email field is rejected", tampered(lambda r: r["entries"][2].update(amount_usd=500)))
    check("a wrong root is rejected", tampered(lambda r: r.update(root=ZERO)))
    check("a second public link for the same handle is rejected",
          raises(lambda: new_entry(json.loads(json.dumps(reg)), "SILVER", "ALICE", issued="2026-12-18")))
    check("bad handles and dates are rejected",
          raises(lambda: new_entry(empty_registry(), "GOLD", "-bad", issued="2026-12-18"))
          and raises(lambda: new_entry(empty_registry(), "GOLD", "a--b", issued="2026-12-18"))
          and raises(lambda: new_entry(empty_registry(), "GOLD", "ok", issued="2026-13-40")))

    body = ("### How did you donate?\n\nGitHub Sponsors\n\n### Tier you donated at\n\nGold ($100)\n\n"
            "### Display name (optional)\n\nDana R.\n\n### Public listing\n\n- [X] Show my display name\n\n"
            "### Terms\n\n- [X] I understand\n")
    issue = {"user": {"login": "dana"}, "body": body,
             "labels": [{"name": "founder-claim"}, {"name": "founder-verified"}, {"name": "tier:gold"}]}
    check("issue form claim: author handle, maintainer's tier label, consented display name",
          claim_from_issue(issue) == ("dana", "GOLD", "Dana R.", "github-sponsors"))
    no_consent = dict(issue, body=body.replace("- [X] Show my display name", "- [ ] Show my display name"))
    check("no listing consent → no display name stored", claim_from_issue(no_consent)[2] is None)
    check("claim without a tier label, or with two, is refused",
          raises(lambda: claim_from_issue(dict(issue, labels=issue["labels"][:2])))
          and raises(lambda: claim_from_issue(dict(issue, labels=issue["labels"] + [{"name": "tier:legacy"}]))))
    check("claim without the maintainer's founder-verified label is refused",
          raises(lambda: claim_from_issue(dict(issue, labels=[{"name": "founder-claim"}, {"name": "tier:gold"}]))))

    here = os.path.dirname(os.path.abspath(__file__))
    shipped = os.path.join(here, "..", "founders", "registry.json")
    if os.path.exists(shipped):
        n = verify_registry(load(shipped))
        check("founders/registry.json verifies", True, "%d link(s)" % n)

    passed = sum(1 for _, ok in results if ok)
    print("\n  %d/%d founder-link checks passed" % (passed, len(results)))
    return passed == len(results)


# ─── command line ────────────────────────────────────────────────────────────
def cli(argv):
    if not argv:
        return 0 if main() else 1
    ap = argparse.ArgumentParser(prog="founder_links.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify")
    v.add_argument("--registry", required=True)
    a = sub.add_parser("add")
    a.add_argument("--registry", required=True)
    a.add_argument("--tier", required=True, choices=sorted(TIER_CODE))
    a.add_argument("--handle", required=True)
    a.add_argument("--display-name")
    a.add_argument("--private", action="store_true")
    a.add_argument("--source", default="github-sponsors", choices=SOURCES)
    a.add_argument("--date")
    t = sub.add_parser("tier-for")
    t.add_argument("--usd", type=float, required=True)
    c = sub.add_parser("claim-from-event")
    c.add_argument("--registry", required=True)
    c.add_argument("--date")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "verify":
            print("ok: %d Founder Link(s), root %s" % (verify_registry(load(args.registry)), load(args.registry)["root"]))
        elif args.cmd == "tier-for":
            print(tier_for_usd(args.usd) or "below the $10 minimum")
        elif args.cmd == "add":
            reg = load(args.registry)
            entry, nonce = new_entry(reg, args.tier, args.handle, args.display_name, args.private,
                                     args.source, args.date)
            save(args.registry, reg)
            print("added Founder Link #%d (%s), tile %s" % (entry["serial"], entry["tier"], entry["tile"]))
            if nonce:
                print("PRIVATE NONCE for @%s — send it to them privately, it is stored nowhere: %s"
                      % (args.handle, nonce), file=sys.stderr)
        elif args.cmd == "claim-from-event":
            with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
                event = json.load(f)
            handle, tier, display, source = claim_from_issue(event["issue"])
            reg = load(args.registry)
            entry, _ = new_entry(reg, tier, handle, display, False, source, args.date)
            save(args.registry, reg)
            out = os.environ.get("GITHUB_OUTPUT")
            if out:
                with open(out, "a", encoding="utf-8") as f:
                    f.write("serial=%d\ntier=%s\nhandle=%s\ntile=%s\n" % (entry["serial"], tier, handle, entry["tile"]))
            print("added Founder Link #%d (%s) for @%s" % (entry["serial"], tier, handle))
    except (ValueError, KeyError, OSError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
