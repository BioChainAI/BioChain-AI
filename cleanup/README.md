# Cleanup Links

**One bag of trash = one Cleanup Link.** Pick up litter, bag it, photograph the bags, post the photo
publicly on Instagram and tag **@ebayednoob_ai** (or the Mycelic Labs account) in the photo. Every
night the bag counter reads the posts that tag us, counts the filled bags, and proposes the new
Links for the ledger. Links are the gas a holder spends to run seed-growth simulations on BioChain.

| File | What it is |
| --- | --- |
| [`ledger.json`](ledger.json) | The ledger: every Link minted and spent, as an append-only SHA3-256 hash chain |
| [`queue.json`](queue.json) | Posts the counter was not sure about, waiting for a maintainer |
| [`accounts.json`](accounts.json) | Which Instagram accounts to read, the start date and the counting model |
| [`../protocol/cleanup_links.py`](../protocol/cleanup_links.py) | The ledger format (CLEANUP-LINK-1, draft), its rules, verifier and self-test |
| [`../tools/cleanup_ingest.py`](../tools/cleanup_ingest.py) | The nightly ingest, and the `queue` / `approve` / `reject` commands |
| [`../.github/workflows/cleanup-nightly.yml`](../.github/workflows/cleanup-nightly.yml) | Runs the ingest at 07:00 UTC and opens a pull request |

## How a night works

1. The workflow reads each account's **tags** edge in the Instagram Graph API: public posts where
   someone tagged the account in the photo. Posts before `since`, posts by our own accounts and
   posts already handled are skipped.
2. It downloads each photo and hashes it: SHA3-256 of the bytes, and a 64-bit perceptual hash
   (dHash) that catches the same photo cropped or re-posted.
3. A vision model (Claude Opus 5.5) counts the filled trash bags. A confident count of 1 to 10 mints
   that many Links (`"review": "model"`). An unsure count, a video, a near-duplicate photo or any
   error puts the post in the queue instead.
4. The workflow commits the ledger and queue to a branch and opens a pull request. **Links count
   once a maintainer merges it.** Before merging, settle the queue on that branch:

```bash
python3 tools/cleanup_ingest.py queue                         # lists each post with its permalink
python3 tools/cleanup_ingest.py approve --post 3fa91c --bags 2
python3 tools/cleanup_ingest.py reject  --post 8be02d --reason "shopping bags, not trash"
python3 protocol/cleanup_links.py balances --ledger cleanup/ledger.json
```

Spending Links as simulation gas: `python3 protocol/cleanup_links.py spend --ledger cleanup/ledger.json
--handle someone --links 3 --purpose seed-sim-0001`.

## Rules the ledger enforces

`protocol/cleanup_links.py verify` refuses a ledger that breaks any of these, and CI runs it:

- **1 bag = 1 Link,** 1 to 10 bags per post, at most 20 Links per person per posting day.
- **One post, one mint.** The same post (by media id) or the same image bytes can never mint twice,
  even when a post tags both accounts. A photo within 6 bits of an earlier one is held for a human.
- **The post must tag one of our accounts,** and our own accounts can never mint Links.
- **No one spends more than they hold.**
- **Append-only.** Each entry stores the SHA3-256 of the one before it, and the root is a Merkle
  root over all of them. Raising an old count, deleting a spend or reordering breaks the chain.
- **Hashes only.** No photo, URL, caption or media id is stored in the ledger. The holder is the
  public Instagram username that posted the photo.

## Why SHA3, and what "quantum forward" means here

The chain uses only hashes (SHA3-256), no RSA or elliptic-curve signatures, so nothing in it is
broken by Shor's algorithm. Grover's search halves a hash's preimage strength, which leaves 128
bits for SHA3-256. The next step is to sign each merged root with a post-quantum signature
(ML-DSA, FIPS 204) and to timestamp it (for example with OpenTimestamps); both belong to the
genesis key ceremony and are not done yet. Each entry also carries a 64-bit SHDCCP-EINSTEIN-1 tile
(Form 2, CRT core = serial, `stream_slot` 4 for mint, 5 for spend) as its routing label.

## One-time setup

- [ ] Make @ebayednoob_ai (and the Mycelic Labs account) an Instagram **professional** account
      (Business or Creator) and connect each to a Facebook Page.
- [ ] In the [Meta developer dashboard](https://developers.facebook.com/), create an app with
      Facebook Login for Business and request **instagram_basic**, **instagram_manage_comments** and
      **pages_read_engagement**, the permissions the
      [tags endpoint](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/tags)
      lists. Accounts you manage yourself can usually work in development mode before app review.
- [ ] Get each account's Instagram user id and a long-lived access token. Long-lived tokens expire
      after about 60 days, so set a reminder to refresh them.
- [ ] Add repository secrets: `ANTHROPIC_API_KEY`, `IG_USER_ID_EBAYEDNOOB_AI`,
      `IG_TOKEN_EBAYEDNOOB_AI`. For the Mycelic Labs account, add its entry to `accounts.json`, its
      two secrets to the workflow's `env`, and its username to `accounts` in `ledger.json`.
- [ ] Settings › Actions › General: turn on **Allow GitHub Actions to create and approve pull requests**.
- [ ] Protect `main` so ledger changes need a reviewed pull request.
- [ ] Publish the program rules (below) where people will see them before they post.

To try it without the model, `python3 tools/cleanup_ingest.py run --classifier human` sends every
post to the queue. The offline test is `python3 -B -I tests/protocol/test_cleanup_ingest.py`.

## Before launch: things to decide

- **Public usernames.** The ledger is public and permanent, and a hash chain cannot forget an entry.
  Say in the rules that tagging us puts your username on the public ledger. If you would rather not,
  the holder can become a salted commitment, as private Founder Links do.
- **What a Link is.** This draft treats a Link as a utility credit inside BioChain AI: earned by
  cleaning up, spent as simulation gas, not sold. Calling it the equivalent of a Bitcoin, selling
  Links, or letting them be exchanged for money can bring securities, money-transmission or tax
  rules into play. Get legal advice before any of those. Founder Links stay separate and are never
  coins (see [`../founders/README.md`](../founders/README.md)).
- **It is a promotion on Instagram.** Rewarding people for tagging an account is a promotion under
  Meta's terms: the official rules must release Instagram from liability and say the program is not
  run by Instagram. Do not ask people to tag friends or tag themselves in content they are not in.
- **Safety.** Ask people to wear gloves, skip sharps and hazardous waste, and dispose of the bags
  properly; a Link is for trash collected, not trash moved.
