#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Schism-Labs-AI. See NOTICE.
"""
Sponsor Ledger — every GitHub Sponsors event for BioChain AI, in one hash chain (SPONSOR-LEDGER-1, draft).

Founder Links (founder_links.py) record who is thanked. This ledger records what happened: each
sponsorship that started, changed tier, was cancelled or was refunded, in order, so any sponsor can be
traced from their first event to their current state, and linked to their Founder Link when they have one.

The ledger (sponsors/ledger.json) uses the same construction as the Founder Link registry:

    leaf(e)  = SHA-256(0x00 || canonical_json(e))
    e.prev   = leaf(previous event)             (64 zeros for event 1)
    root     = Merkle root over every leaf       (node = SHA-256(0x01 || left || right))

so changing, reordering or dropping an old event breaks every later `prev` and the root. Each event
carries a 64-bit label tile on the SHDCCP-EINSTEIN-1 fields, like a Founder Link: Form 2, CRT core = seq,
stream_slot = level code, scale_reg = action code. The tile routes and displays; the hashes authenticate.

What an event stores: seq, date, action, cadence (monthly or one-time), level (a bucket of the tier's
public price: SUPPORTER under $10, then the Founder Link tiers FOUNDING, SILVER, GOLD, LEGACY), the level
before a tier change, the sponsor, the payment route, a reference that makes each GitHub event count once,
the sponsor's Founder Link serial when they hold a public one, prev and tile. Never an amount, email,
address, payment id or GitHub node id: the schema rejects unknown keys so they cannot slip in.

Who the sponsor is:
  - a sponsor whose GitHub sponsorship is public is stored by handle (GitHub already lists them publicly);
  - a private sponsor is stored as a pseudonym, HMAC-SHA256(key, handle)[:128 bits]. The same sponsor always
    gets the same pseudonym, so their history still links up, but nobody without the key can tell who it is.
The key (SPONSOR_LEDGER_KEY, an Actions secret, 64+ hex characters) also keys `ref`, so the ledger never
reveals GitHub's activity ids. Keep it forever: a new key gives every private sponsor a new pseudonym.

Pure standard library, deterministic. Usage:

    python3 sponsor_ledger.py                       # self-test (what CI runs)
    python3 sponsor_ledger.py verify --ledger PATH [--registry founders/registry.json]
    python3 sponsor_ledger.py report --ledger PATH [--registry PATH] [--markdown]
    python3 sponsor_ledger.py sync   --ledger PATH --registry PATH [--from-json FILE]
        (reads SPONSOR_LEDGER_KEY; without --from-json it also reads SPONSORS_TOKEN and asks the GitHub
         GraphQL API for every Sponsors activity of SPONSORABLE, oldest first)
    python3 sponsor_ledger.py add    --ledger PATH --registry PATH --action NEW --cadence one-time
                                     --usd 50 --handle octocat [--private] [--via other] [--date YYYY-MM-DD]
        (a sponsorship that did not come through GitHub Sponsors; --private needs SPONSOR_LEDGER_KEY)
"""

import argparse
import datetime as _dt
import hashlib
import hmac
import json
import os
import re
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import founder_links as fl  # noqa: E402  (same folder; -I keeps it off sys.path otherwise)

SPEC = "SPONSOR-LEDGER-1"
SPONSORABLE = "BioChainAI"
CHAIN_ID = fl.CHAIN_ID
ZERO = fl.ZERO
GRAPHQL_URL = "https://api.github.com/graphql"

LEVELS = ("FOUNDING", "SILVER", "GOLD", "LEGACY", "SUPPORTER")      # codes 0-3 match Founder Link tiers
LEVEL_CODE = {name: code for code, name in enumerate(LEVELS)}
NO_LEVEL = 15
ACTIONS = ("NEW", "TIER_CHANGE", "CANCELLED", "REFUND")
ACTION_CODE = {name: code for code, name in enumerate(ACTIONS)}
GITHUB_ACTIONS = {"NEW_SPONSORSHIP": "NEW", "TIER_CHANGE": "TIER_CHANGE",
                  "CANCELLED_SPONSORSHIP": "CANCELLED", "REFUND": "REFUND"}
CADENCES = ("monthly", "one-time")
VIAS = ("github-sponsors", "patreon", "other")
ACCOUNTS = ("user", "org")

HEX32_RE = re.compile(r"^[0-9a-f]{32}$")
EVENT_KEYS = {"seq", "date", "action", "cadence", "level", "prev_level", "sponsor", "via", "ref",
              "founder_serial", "prev", "tile"}
LEDGER_KEYS = {"spec", "sponsorable", "chain", "events", "root"}


# ─── tile (SHDCCP-EINSTEIN-1 fields, as in founder_links.py) ────────────────────
def event_tile(seq, level, action):
    core = fl.founder_tile(seq, "FOUNDING") & ((1 << 30) - 1)           # CRT core of seq, bits 0-29
    slot = NO_LEVEL if level is None else LEVEL_CODE[level]
    return core | (ACTION_CODE[action] << 32) | (slot << 36) | (fl.FORM_PRIME_TRIPLET_CRT << 40)


def tile_hex(seq, level, action):
    return "0x%016x" % event_tile(seq, level, action)


def decode_tile(word):
    """(seq, level or None, action) from an event tile."""
    if type(word) is not int or not 0 <= word < 1 << 64 or word >> 44 or (word >> 30) & 3:
        raise ValueError("not a SPONSOR-LEDGER-1 tile")
    action, slot = (word >> 32) & 15, (word >> 36) & 15
    if action >= len(ACTIONS) or (slot >= len(LEVELS) and slot != NO_LEVEL):
        raise ValueError("unknown action or level code")
    seq, _ = fl.decode_tile((word & ((1 << 30) - 1)) | (fl.FORM_PRIME_TRIPLET_CRT << 40))
    return seq, (None if slot == NO_LEVEL else LEVELS[slot]), ACTIONS[action]


# ─── levels and keyed ids ──────────────────────────────────────────────────────
def level_for_usd(usd):
    if usd is None:
        return None
    return fl.tier_for_usd(usd) or "SUPPORTER"


def load_key(env=None):
    raw = (env if env is not None else os.environ).get("SPONSOR_LEDGER_KEY", "").strip()
    if not re.fullmatch(r"[0-9a-fA-F]{64,}", raw) or len(raw) % 2:
        raise ValueError("SPONSOR_LEDGER_KEY must be at least 64 hex characters (32 bytes)")
    return bytes.fromhex(raw)


def _mac(key, kind, value):
    msg = "%s|%s|%s" % (SPEC, kind, value)
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def pseudonym(key, handle):
    return _mac(key, "sponsor", handle.lower())


def activity_ref(key, activity_id):
    return _mac(key, "activity", activity_id)


# ─── ledger ────────────────────────────────────────────────────────────────────
def empty_ledger():
    return {"spec": SPEC, "sponsorable": SPONSORABLE, "chain": CHAIN_ID, "events": [], "root": ZERO}


def sponsor_key(s):
    return ("gh:" + s["handle"].lower()) if s["kind"] == "github" else ("p:" + s["id"])


def founder_serials(registry):
    """{lowercase handle: serial} for public Founder Links."""
    if registry is None:
        return {}
    fl.verify_registry(registry)
    return {e["holder"]["handle"].lower(): e["serial"] for e in registry["entries"] if e["holder"]["kind"] == "github"}


def append_event(ledger, *, date, action, cadence, level, prev_level, sponsor, via, ref, registry=None):
    """Append one event (in place) and return it. Refs already in the ledger are refused."""
    verify_ledger(ledger)
    events = ledger["events"]
    if any(e["ref"] == ref for e in events):
        raise ValueError("event %s is already in the ledger" % ref)
    serial = None
    if sponsor["kind"] == "github":
        serial = founder_serials(registry).get(sponsor["handle"].lower())
    seq = len(events) + 1
    event = {
        "seq": seq, "date": date, "action": action, "cadence": cadence, "level": level,
        "prev_level": prev_level, "sponsor": sponsor, "via": via, "ref": ref, "founder_serial": serial,
        "prev": fl.leaf_hash(events[-1]) if events else ZERO, "tile": tile_hex(seq, level, action),
    }
    events.append(event)
    ledger["root"] = fl.merkle_root([fl.leaf_hash(e) for e in events])
    verify_ledger(ledger, registry)
    return event


def _check_sponsor(s, where):
    if not isinstance(s, dict):
        raise ValueError(where + "bad sponsor")
    if s.get("kind") == "github" and set(s) == {"kind", "handle", "account"}:
        if not isinstance(s["handle"], str) or not fl.HANDLE_RE.match(s["handle"]) or s["account"] not in ACCOUNTS:
            raise ValueError(where + "bad GitHub sponsor")
    elif s.get("kind") == "pseudonym" and set(s) == {"kind", "id"}:
        if not isinstance(s["id"], str) or not HEX32_RE.match(s["id"]):
            raise ValueError(where + "bad pseudonym")
    else:
        raise ValueError(where + "sponsor must be a GitHub handle or a pseudonym")


def verify_ledger(ledger, registry=None):
    """Raise ValueError at the first problem; return the number of events when all is well.
    With the Founder Link registry, every founder_serial must name that sponsor's public link."""
    if not isinstance(ledger, dict) or set(ledger) != LEDGER_KEYS:
        raise ValueError("ledger must have exactly the keys %s" % sorted(LEDGER_KEYS))
    if ledger["spec"] != SPEC or ledger["sponsorable"] != SPONSORABLE or ledger["chain"] != CHAIN_ID:
        raise ValueError("wrong spec, sponsorable or chain id")
    events = ledger["events"]
    if not isinstance(events, list):
        raise ValueError("events must be a list")
    serials = founder_serials(registry) if registry is not None else None
    prev, refs = ZERO, set()
    for i, e in enumerate(events, 1):
        where = "event %d: " % i
        if not isinstance(e, dict) or set(e) != EVENT_KEYS:
            raise ValueError(where + "must have exactly the keys %s" % sorted(EVENT_KEYS))
        if type(e["seq"]) is not int or e["seq"] != i:
            raise ValueError(where + "seq must run 1, 2, 3, … with no gaps")
        if not isinstance(e["date"], str) or not fl.DATE_RE.match(e["date"]):
            raise ValueError(where + "bad date")
        _dt.date.fromisoformat(e["date"])
        if e["action"] not in ACTIONS:
            raise ValueError(where + "unknown action")
        if e["cadence"] not in CADENCES and e["cadence"] is not None:
            raise ValueError(where + "unknown cadence")
        for k in ("level", "prev_level"):
            if e[k] is not None and e[k] not in LEVEL_CODE:
                raise ValueError(where + "unknown " + k)
        if e["action"] != "TIER_CHANGE" and e["prev_level"] is not None:
            raise ValueError(where + "prev_level is only for tier changes")
        if e["action"] == "NEW" and e["level"] is None:
            raise ValueError(where + "a new sponsorship needs a level")
        _check_sponsor(e["sponsor"], where)
        if e["via"] not in VIAS:
            raise ValueError(where + "unknown payment route")
        if not isinstance(e["ref"], str) or not HEX32_RE.match(e["ref"]) or e["ref"] in refs:
            raise ValueError(where + "ref must be 32 hex characters and unique")
        refs.add(e["ref"])
        fs = e["founder_serial"]
        if fs is not None:
            if type(fs) is not int or fs < 1 or e["sponsor"]["kind"] != "github":
                raise ValueError(where + "founder_serial must be a public sponsor's Founder Link serial")
            if serials is not None and serials.get(e["sponsor"]["handle"].lower()) != fs:
                raise ValueError(where + "founder_serial does not match the Founder Link registry")
        if e["prev"] != prev:
            raise ValueError(where + "prev does not match the previous event (history was changed)")
        if e["tile"] != tile_hex(i, e["level"], e["action"]):
            raise ValueError(where + "tile does not match seq, level and action")
        prev = fl.leaf_hash(e)
    if ledger["root"] != fl.merkle_root([fl.leaf_hash(e) for e in events]):
        raise ValueError("root does not match the events")
    return len(events)


# ─── GitHub Sponsors activity → events ─────────────────────────────────────────
QUERY = """
query($login: String!, $after: String) {
  repositoryOwner(login: $login) {
    ... on Sponsorable {
      sponsorsActivities(first: 100, after: $after, period: ALL, includePrivate: true,
                         orderBy: {field: TIMESTAMP, direction: ASC},
                         actions: [NEW_SPONSORSHIP, TIER_CHANGE, CANCELLED_SPONSORSHIP, REFUND]) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id action timestamp currentPrivacyLevel paymentSource
          sponsor { __typename ... on User { login } ... on Organization { login } }
          sponsorsTier { monthlyPriceInDollars isOneTime }
          previousSponsorsTier { monthlyPriceInDollars isOneTime }
        }
      }
    }
  }
}
"""


def fetch_activities(token, login=SPONSORABLE, opener=urllib.request.urlopen):
    """Every Sponsors activity of `login`, oldest first. The token must belong to the sponsorable account
    (a classic token with read:user, plus read:org for an organization) to see private sponsors."""
    nodes, after = [], None
    while True:
        body = json.dumps({"query": QUERY, "variables": {"login": login, "after": after}}).encode("utf-8")
        req = urllib.request.Request(GRAPHQL_URL, data=body, method="POST", headers={
            "Authorization": "bearer " + token, "Content-Type": "application/json",
            "User-Agent": "biochain-sponsor-ledger"})
        with opener(req, timeout=60) as resp:
            data = json.load(resp)
        if data.get("errors"):
            raise ValueError("GitHub API: %s" % "; ".join(str(e.get("message")) for e in data["errors"]))
        owner = (data.get("data") or {}).get("repositoryOwner") or {}
        conn = owner.get("sponsorsActivities")
        if conn is None:
            raise ValueError("%s is not a sponsorable account, or the token cannot read its Sponsors activity" % login)
        nodes.extend(conn["nodes"])
        if not conn["pageInfo"]["hasNextPage"]:
            return nodes
        after = conn["pageInfo"]["endCursor"]


def event_from_activity(node, key):
    """The fields of one ledger event from one GitHub SponsorsActivity node, or None to skip it."""
    action = GITHUB_ACTIONS.get(node.get("action"))
    if action is None:
        return None
    ts = node.get("timestamp")
    if not isinstance(ts, str) or not fl.DATE_RE.match(ts[:10]):
        raise ValueError("activity without a timestamp")
    sp = node.get("sponsor") or {}
    login = sp.get("login")
    if not isinstance(login, str) or not fl.HANDLE_RE.match(login):
        login = None                                                   # deleted or hidden account
    if login and node.get("currentPrivacyLevel") == "PUBLIC":
        sponsor = {"kind": "github", "handle": login,
                   "account": "org" if sp.get("__typename") == "Organization" else "user"}
    else:
        sponsor = {"kind": "pseudonym", "id": pseudonym(key, login or ("unknown:" + str(node.get("id"))))}
    tier, before = node.get("sponsorsTier"), node.get("previousSponsorsTier")
    usd = lambda t: t.get("monthlyPriceInDollars") if isinstance(t, dict) else None
    cadence = None if not isinstance(tier, dict) else ("one-time" if tier.get("isOneTime") else "monthly")
    return {
        "date": ts[:10], "action": action, "cadence": cadence, "level": level_for_usd(usd(tier)),
        "prev_level": level_for_usd(usd(before)) if action == "TIER_CHANGE" else None,
        "sponsor": sponsor, "via": "patreon" if node.get("paymentSource") == "PATREON" else "github-sponsors",
        "ref": activity_ref(key, str(node["id"])),
    }


def sync(ledger, activities, key, registry=None):
    """Append every activity not yet in the ledger, oldest first. Returns the new events."""
    known = {e["ref"] for e in ledger["events"]}
    fresh = [ev for ev in (event_from_activity(n, key) for n in
                           sorted(activities, key=lambda n: (str(n.get("timestamp")), str(n.get("id")))))
             if ev is not None and ev["ref"] not in known]
    return [append_event(ledger, registry=registry, **ev) for ev in fresh]


# ─── tracing ───────────────────────────────────────────────────────────────────
def trace(ledger, registry=None):
    """One record per sponsor: their whole history and where they stand now."""
    out = {}
    for e in ledger["events"]:
        k = sponsor_key(e["sponsor"])
        t = out.setdefault(k, {"sponsor": e["sponsor"], "first": e["date"], "events": [], "level": None,
                               "cadence": None, "status": None, "founder_serial": None})
        t["events"].append(e["seq"])
        t["last"] = e["date"]
        if e["action"] in ("NEW", "TIER_CHANGE"):
            t["level"], t["cadence"] = e["level"] or t["level"], e["cadence"] or t["cadence"]
            t["status"] = "one-time" if t["cadence"] == "one-time" else "active"
        elif e["action"] == "CANCELLED":
            t["status"] = "ended"
        elif e["action"] == "REFUND":
            t["status"] = "refunded"
        t["founder_serial"] = e["founder_serial"] or t["founder_serial"]
    serials = founder_serials(registry)
    for t in out.values():
        if t["sponsor"]["kind"] == "github":
            t["founder_serial"] = serials.get(t["sponsor"]["handle"].lower(), t["founder_serial"])
    return list(out.values())


def founder_candidates(traces):
    """Public sponsors who gave a one-time sponsorship at $10 or more but hold no Founder Link yet."""
    return [t for t in traces if t["sponsor"]["kind"] == "github" and t["founder_serial"] is None
            and t["cadence"] == "one-time" and t["level"] in fl.TIER_CODE and t["status"] != "refunded"]


def _who(s):
    return "@" + s["handle"] if s["kind"] == "github" else "private " + s["id"][:8]


def report(ledger, registry=None, markdown=False):
    traces = trace(ledger, registry)
    lines = []
    if markdown:
        lines += ["| Sponsor | Since | Level | Cadence | Status | Founder Link | Events |",
                  "| --- | --- | --- | --- | --- | --- | --- |"]
        for t in traces:
            lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
                _who(t["sponsor"]), t["first"], t["level"] or "–", t["cadence"] or "–", t["status"] or "–",
                ("#%d" % t["founder_serial"]) if t["founder_serial"] else "–",
                ", ".join("#%d" % s for s in t["events"])))
    else:
        for t in traces:
            lines.append("%-24s since %s  %-9s %-8s %-8s founder %-5s events %s" % (
                _who(t["sponsor"]), t["first"], t["level"] or "-", t["cadence"] or "-", t["status"] or "-",
                ("#%d" % t["founder_serial"]) if t["founder_serial"] else "-",
                ",".join(str(s) for s in t["events"])))
    cands = founder_candidates(traces)
    if cands:
        lines.append("")
        lines.append("Eligible for a Founder Link (no claim yet): " + ", ".join(
            "%s (%s)" % (_who(t["sponsor"]), t["level"]) for t in cands))
    return "\n".join(lines)


# ─── files ─────────────────────────────────────────────────────────────────────
def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(path, ledger, registry=None):
    verify_ledger(ledger, registry)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(ledger, f, indent=2, ensure_ascii=False)
        f.write("\n")


# ─── self-test ─────────────────────────────────────────────────────────────────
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

    print("SPONSOR-LEDGER-1 self-test")
    key = bytes(range(32))
    reg = fl.empty_registry()
    fl.new_entry(reg, "GOLD", "alice", issued="2026-12-15")

    def node(i, action, ts, login, privacy="PUBLIC", usd=None, one_time=False, before=None, kind="User"):
        return {"id": "SA_%d" % i, "action": action, "timestamp": ts, "currentPrivacyLevel": privacy,
                "paymentSource": "GITHUB", "sponsor": {"__typename": kind, "login": login} if login else None,
                "sponsorsTier": None if usd is None else {"monthlyPriceInDollars": usd, "isOneTime": one_time},
                "previousSponsorsTier": None if before is None else {"monthlyPriceInDollars": before, "isOneTime": False}}

    acts = [
        node(3, "TIER_CHANGE", "2026-12-03T10:00:00Z", "bob", "PRIVATE", usd=50, before=5),
        node(1, "NEW_SPONSORSHIP", "2026-12-01T09:00:00Z", "alice", usd=100, one_time=True),
        node(2, "NEW_SPONSORSHIP", "2026-12-02T09:00:00Z", "bob", "PRIVATE", usd=5),
        node(4, "NEW_SPONSORSHIP", "2026-12-04T09:00:00Z", "acme-labs", usd=500, kind="Organization"),
        node(5, "CANCELLED_SPONSORSHIP", "2026-12-05T09:00:00Z", "bob", "PRIVATE", usd=50),
        node(6, "PENDING_CHANGE", "2026-12-06T09:00:00Z", "acme-labs", usd=10),
        node(7, "NEW_SPONSORSHIP", "2026-12-07T09:00:00Z", "dana", usd=25, one_time=True),
        node(8, "NEW_SPONSORSHIP", "2026-12-08T09:00:00Z", None, "PRIVATE", usd=1),
    ]
    led = empty_ledger()
    check("empty ledger verifies", verify_ledger(led) == 0)
    new = sync(led, acts, key, reg)
    check("sync appends the 7 recorded actions oldest first, skipping PENDING_CHANGE",
          [e["action"] for e in new] == ["NEW", "NEW", "TIER_CHANGE", "NEW", "CANCELLED", "NEW", "NEW"]
          and [e["date"][-2:] for e in new] == ["01", "02", "03", "04", "05", "07", "08"])
    check("ledger verifies against the Founder Link registry", verify_ledger(led, reg) == 7,
          "root %s…" % led["root"][:16])
    check("a second sync of the same activity adds nothing", sync(led, acts, key, reg) == [])
    e = led["events"]
    check("levels bucket the tier price: $100 GOLD, $5 SUPPORTER, $50 SILVER, $500 LEGACY, $25 FOUNDING",
          [x["level"] for x in e[:4]] + [e[5]["level"]] == ["GOLD", "SUPPORTER", "SILVER", "LEGACY", "FOUNDING"])
    check("tier change keeps the level before it", e[2]["prev_level"] == "SUPPORTER" and e[0]["prev_level"] is None)
    check("public sponsor by handle, org marked as org",
          e[0]["sponsor"] == {"kind": "github", "handle": "alice", "account": "user"}
          and e[3]["sponsor"]["account"] == "org")
    check("a private sponsor gets one stable pseudonym, and the handle is stored nowhere",
          e[1]["sponsor"] == e[2]["sponsor"] == e[4]["sponsor"] == {"kind": "pseudonym", "id": pseudonym(key, "BOB")}
          and "bob" not in json.dumps(led))
    check("GitHub activity ids are not stored", "SA_" not in json.dumps(led))
    check("a deleted account is a pseudonym too", e[6]["sponsor"]["kind"] == "pseudonym")
    check("alice's events link to her Founder Link #1", e[0]["founder_serial"] == 1 and e[3]["founder_serial"] is None)
    check("tiles round-trip seq, level and action",
          all(decode_tile(int(x["tile"], 16)) == (x["seq"], x["level"], x["action"]) for x in e),
          ", ".join(x["tile"] for x in e[:3]) + ", …")
    tr = {_who(t["sponsor"]): t for t in trace(led, reg)}
    bob = tr["private " + pseudonym(key, "bob")[:8]]
    check("trace: bob's three events, last level SILVER, ended",
          bob["events"] == [2, 3, 5] and bob["level"] == "SILVER" and bob["status"] == "ended")
    check("trace: acme-labs active LEGACY, alice one-time GOLD with Founder Link #1",
          tr["@acme-labs"]["status"] == "active" and tr["@alice"]["founder_serial"] == 1)
    check("Founder Link candidates: dana only (one-time, $10 or more, public, no link yet)",
          [t["sponsor"].get("handle") for t in founder_candidates(trace(led, reg))] == ["dana"])
    check("report names the candidate", "Eligible for a Founder Link (no claim yet): @dana (FOUNDING)" in report(led, reg))

    def tampered(mut, registry=None):
        r = json.loads(json.dumps(led))
        mut(r)
        return raises(lambda: verify_ledger(r, registry))

    check("editing an old event breaks the chain", tampered(lambda r: r["events"][1].update(level="GOLD",
                                                                                          tile=tile_hex(2, "GOLD", "NEW"))))
    check("dropping an event is rejected", tampered(lambda r: r["events"].pop(2)))
    check("a wrong root is rejected", tampered(lambda r: r.update(root=ZERO)))
    check("an amount, email or node id field is rejected", tampered(lambda r: r["events"][0].update(amount_usd=100)))
    check("a handle hidden inside a pseudonym record is rejected",
          tampered(lambda r: r["events"][1]["sponsor"].update(handle="bob")))
    check("a founder_serial the registry does not back is rejected",
          tampered(lambda r: r["events"][3].update(founder_serial=1), reg))
    check("adding the same event twice is refused",
          raises(lambda: append_event(json.loads(json.dumps(led)), registry=reg,
                                      **event_from_activity(acts[1], key))))
    check("a weak or missing key is refused",
          raises(lambda: load_key({})) and raises(lambda: load_key({"SPONSOR_LEDGER_KEY": "ab" * 8}))
          and load_key({"SPONSOR_LEDGER_KEY": "ab" * 32}) == b"\xab" * 32)

    pages = [{"data": {"repositoryOwner": {"sponsorsActivities": {
        "pageInfo": {"hasNextPage": i == 0, "endCursor": "c1" if i == 0 else None}, "nodes": [acts[i]]}}}}
        for i in range(2)]
    seen = []

    class Resp:
        def __init__(self, d):
            self.d = d

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, *a):
            return json.dumps(self.d).encode()

    def opener(req, timeout):
        seen.append(json.loads(req.data)["variables"]["after"])
        return Resp(pages[len(seen) - 1])

    got = fetch_activities("t0k3n", opener=opener)
    check("fetch follows pages until hasNextPage is false", got == acts[:2] and seen == [None, "c1"])

    here = os.path.dirname(os.path.abspath(__file__))
    shipped = os.path.join(here, "..", "sponsors", "ledger.json")
    registry = os.path.join(here, "..", "founders", "registry.json")
    if os.path.exists(shipped):
        n = verify_ledger(load(shipped), load(registry))
        check("sponsors/ledger.json verifies against founders/registry.json", True, "%d event(s)" % n)

    passed = sum(1 for _, ok in results if ok)
    print("\n  %d/%d sponsor-ledger checks passed" % (passed, len(results)))
    return passed == len(results)


# ─── command line ──────────────────────────────────────────────────────────────
def cli(argv):
    if not argv:
        return 0 if main() else 1
    ap = argparse.ArgumentParser(prog="sponsor_ledger.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("verify", "report", "sync", "add"):
        p = sub.add_parser(name)
        p.add_argument("--ledger", required=True)
        p.add_argument("--registry", required=name in ("sync", "add"))
    sub.choices["report"].add_argument("--markdown", action="store_true")
    sub.choices["sync"].add_argument("--from-json", help="a JSON list of SponsorsActivity nodes instead of the API")
    a = sub.choices["add"]
    a.add_argument("--action", required=True, choices=ACTIONS)
    a.add_argument("--cadence", required=True, choices=CADENCES)
    a.add_argument("--usd", type=float, required=True, help="the tier's price, used only to pick the level")
    a.add_argument("--handle", required=True)
    a.add_argument("--account", default="user", choices=ACCOUNTS)
    a.add_argument("--private", action="store_true")
    a.add_argument("--via", default="other", choices=VIAS)
    a.add_argument("--date")
    args = ap.parse_args(argv)
    try:
        led = load(args.ledger)
        reg = load(args.registry) if args.registry else None
        if args.cmd == "verify":
            print("ok: %d event(s), root %s" % (verify_ledger(led, reg), led["root"]))
        elif args.cmd == "report":
            verify_ledger(led, reg)
            print(report(led, reg, args.markdown))
        elif args.cmd == "sync":
            key = load_key()
            if args.from_json:
                acts = load(args.from_json)
            else:
                token = os.environ.get("SPONSORS_TOKEN", "").strip()
                if not token:
                    raise ValueError("SPONSORS_TOKEN is not set")
                acts = fetch_activities(token)
            new = sync(led, acts, key, reg)
            save(args.ledger, led, reg)
            print("sync: %d new event(s), %d in all, root %s" % (len(new), len(led["events"]), led["root"]))
            out = os.environ.get("GITHUB_OUTPUT")
            if out:
                with open(out, "a", encoding="utf-8") as f:
                    f.write("new=%d\ntotal=%d\n" % (len(new), len(led["events"])))
        elif args.cmd == "add":
            if not fl.HANDLE_RE.match(args.handle):
                raise ValueError("not a valid GitHub handle")
            key = load_key()
            date = args.date or _dt.date.today().isoformat()
            _dt.date.fromisoformat(date)
            sponsor = ({"kind": "pseudonym", "id": pseudonym(key, args.handle)} if args.private
                       else {"kind": "github", "handle": args.handle, "account": args.account})
            ref = activity_ref(key, "manual|%s|%s|%s|%d" % (args.handle.lower(), args.action, date, len(led["events"]) + 1))
            e = append_event(led, date=date, action=args.action, cadence=args.cadence,
                             level=level_for_usd(args.usd) if args.action != "CANCELLED" else None,
                             prev_level=None, sponsor=sponsor, via=args.via, ref=ref, registry=reg)
            save(args.ledger, led, reg)
            print("added event #%d (%s, %s), tile %s" % (e["seq"], e["action"], e["level"], e["tile"]))
    except (ValueError, KeyError, OSError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
