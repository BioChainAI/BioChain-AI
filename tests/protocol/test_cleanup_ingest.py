"""Offline test of tools/cleanup_ingest.py: a fake Instagram source and fake bag counters drive
one nightly run, then a maintainer approves and rejects queued posts. No network, no API key.

Run: python3 -B -I tests/protocol/test_cleanup_ingest.py
"""
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "protocol"))
sys.path.insert(0, str(ROOT / "tools"))
import cleanup_links as cl  # noqa: E402
import cleanup_ingest as ci  # noqa: E402

try:
    from PIL import Image
except ImportError:
    Image = None


def photo(seed):
    """A small distinct image: a real PNG when Pillow is present, otherwise opaque bytes."""
    if Image is None:
        return b"\x89PNG\r\n\x1a\n" + bytes([seed]) * 64
    im = Image.new("L", (36, 32))
    im.putdata([((x * (seed + 3)) ^ (y * (seed * 7 + 1))) & 255 for y in range(32) for x in range(36)])
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


class FakeSource:
    def __init__(self, posts):
        self.posts_by_account = posts

    def posts(self, account, since):
        for media, images in self.posts_by_account.get(account["username"], []):
            if media["timestamp"][:10] >= since:
                yield media, (lambda imgs=images: imgs)


class FakeCounter:
    def __init__(self, answers):
        self.answers, self.calls = answers, 0

    def count(self, images):
        self.calls += 1
        return self.answers[len(images)]          # the fake answers by how many photos a post has


def media(mid, user, day, kind="IMAGE"):
    return {"id": mid, "username": user, "media_type": kind, "timestamp": day + "T18:00:00+0000",
            "permalink": "https://www.instagram.com/p/%s/" % mid}


def main():
    results = []

    def check(name, ok):
        results.append(ok)
        print("  %s %s" % ("✓" if ok else "✗", name))

    print("cleanup ingest (offline)")
    config = {"since": "2026-12-19", "accounts": [{"username": "ebayednoob_ai"}, {"username": "mycelic.labs"}]}
    ledger, queue = cl.empty_ledger(["ebayednoob_ai", "mycelic.labs"]), {"spec": "x", "items": []}
    a, b, c = photo(1), photo(2), photo(3)
    posts = {
        "ebayednoob_ai": [
            (media("1001", "Green.Hands", "2026-12-19"), [a]),            # 1 image → counter says 3, sure
            (media("1002", "river_crew", "2026-12-19", "CAROUSEL_ALBUM"), [b, c]),  # 2 images → unsure
            (media("1003", "reel.person", "2026-12-19", "VIDEO"), []),    # no photo → human
            (media("1004", "ebayednoob_ai", "2026-12-19"), [photo(4)]),   # our own post → skipped
            (media("0999", "old.post", "2026-12-01"), [photo(5)]),        # before `since` → never seen
        ],
        "mycelic.labs": [
            (media("1001", "Green.Hands", "2026-12-19"), [a]),            # same post tagging both → once
            (media("1005", "copycat", "2026-12-19"), [a]),                # same bytes, new post → rejected
        ],
    }
    counter = FakeCounter({1: {"trash_bags": 3, "confident": True, "reason": "three full bags"},
                           2: {"trash_bags": 4, "confident": False, "reason": "bags overlap"}})
    stats = ci.process(ledger, queue, config, FakeSource(posts), counter, "2026-12-20", log=lambda *_: None)
    bal = cl.balances(ledger)
    check("a confident count of 3 mints 3 Links to @green.hands, review model",
          bal == {"green.hands": {"minted": 3, "spent": 0, "balance": 3}}
          and ledger["entries"][0]["review"] == "model" and stats["minted"] == 3)
    status = {i["holder"]: i["status"] for i in queue["items"]}
    check("unsure carousel and the video go to a human; the re-used photo is rejected",
          status == {"river_crew": "needs-human", "reel.person": "needs-human", "copycat": "rejected"})
    check("own posts, old posts and a post tagging both accounts are skipped, not double-counted",
          stats["skipped"] == 2 and counter.calls == 2 and len(ledger["entries"]) == 1)
    check("the ledger stores no permalink or media id", "instagram.com" not in str(ledger) and "1001" not in str(ledger))

    again = ci.process(ledger, queue, config, FakeSource(posts), counter, "2026-12-21", log=lambda *_: None)
    check("a second night skips everything already seen", again == {"minted": 0, "queued": 0, "skipped": 6})

    river = ci.find_ref(queue, next(i["post"] for i in queue["items"] if i["holder"] == "river_crew")[:10])
    e = ci.approve(ledger, queue, river, 2, "2026-12-21")
    check("a maintainer approves the carousel at 2 bags, review human",
          e["bags"] == 2 and e["review"] == "human" and cl.verify_ledger(ledger) == 2
          and all(i["holder"] != "river_crew" for i in queue["items"]))
    reel = next(i["post"] for i in queue["items"] if i["holder"] == "reel.person")
    try:
        ci.approve(ledger, queue, reel, 1, "2026-12-21")
        check("a post without a photo hash cannot be approved from the queue", False)
    except ValueError:
        check("a post without a photo hash cannot be approved from the queue", True)
    ci.reject(queue, reel, "no bags visible in the reel", "2026-12-21")
    check("a maintainer rejects the reel", all(i["status"] == "rejected" for i in queue["items"]))

    class Boom:
        def count(self, images):
            raise RuntimeError("API down")
    q2 = {"spec": "x", "items": []}
    s = ci.process(cl.empty_ledger(["ebayednoob_ai"]), q2, {"since": "2026-12-19", "accounts": [{"username": "ebayednoob_ai"}]},
                   FakeSource({"ebayednoob_ai": [(media("2001", "someone", "2026-12-19"), [photo(9)])]}), Boom(), "2026-12-20",
                   log=lambda *_: None)
    check("a counter error queues the post instead of stopping the run",
          s["queued"] == 1 and q2["items"][0]["reason"].startswith("RuntimeError"))
    # signed bind and spend requests, as the console makes them, through the issue form
    import base64, hashlib, json

    def b64(v):
        return base64.urlsafe_b64encode(v.to_bytes(32, "big")).rstrip(b"=").decode("ascii")
    d = 0xC0FFEE
    qx, qy = cl._mul(d, cl._G)
    jwk = {"kty": "EC", "crv": "P-256", "x": b64(qx), "y": b64(qy)}
    key_id = cl.key_id_of(jwk["x"], jwk["y"])
    nonce_k = [12345]

    def attest(content):
        blk = {"format": "attestation/1", "keyId": key_id, "keyVector": "B9B7338D436EDDA2", "epochToken": "EPOCH.1",
               "contentHash": hashlib.sha256(content.encode()).hexdigest()}
        msg = cl.attest_payload(key_id, {"key_vector": blk["keyVector"], "epoch_token": blk["epochToken"],
                                         "content_hash": blk["contentHash"]}).encode()
        e, k = int.from_bytes(hashlib.sha256(msg).digest(), "big"), nonce_k[0]
        nonce_k[0] += 1
        r = cl._mul(k, cl._G)[0] % cl._N
        blk["sig"] = "%064x%064x" % (r, pow(k, -1, cl._N) * (e + r * d) % cl._N)
        return blk

    ident = "0x1D2C3B4A59687F0E"
    bind_req = {"spec": "CLEANUP-LINK-1/request", "kind": "bind", "holder": "green.hands", "identity_id": ident,
                "jwk": jwk, "attestation": attest(cl.bind_content("green.hands", ident, key_id))}
    spend_req = {"spec": "CLEANUP-LINK-1/request", "kind": "spend", "holder": "green.hands", "links": 2,
                 "biochain": "BC-seed-0001", "nonce": 1,
                 "attestation": attest(cl.spend_content("green.hands", 2, "BC-seed-0001", 1))}
    body = "### Signed request\n\n```json\n%s\n```\n\n### Terms\n\n- [X] ok\n" % json.dumps(bind_req)
    check("the issue form's JSON block parses back to the request", ci.request_from_issue_body(body) == bind_req)

    class CommentSource:
        def __init__(self, comments):
            self.comments = comments

        def bind_comment(self, config, holder, code):
            return next((cid for cid, user, text in self.comments if user == holder and code in text.upper()), None)

    code = cl.bind_code("green.hands", ident, key_id)
    try:
        ci.apply_signed_request(ledger, bind_req, config, CommentSource([("c1", "someone.else", code)]), "2026-12-21")
        check("a bind without a comment from that username is refused", False)
    except ValueError:
        check("a bind without a comment from that username is refused", True)
    e = ci.apply_signed_request(ledger, bind_req, config, CommentSource([("c2", "green.hands", "my code " + code.lower())]),
                                "2026-12-21")
    s2 = ci.apply_signed_request(ledger, spend_req, config, CommentSource([]), "2026-12-21")
    check("with the comment the bind lands, then the signed spend burns 2 of 3 Links",
          e["kind"] == "bind" and s2["kind"] == "spend"
          and cl.balances(ledger)["green.hands"] == {"minted": 3, "spent": 2, "balance": 1})

    if Image is not None:
        check("dHash is 16 hex digits and identical for identical photos",
              ci.dhash64(a) == ci.dhash64(photo(1)) and len(ci.dhash64(a)) == 16)

    print("\n  %d/%d ingest checks passed" % (sum(results), len(results)))
    return all(results)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
