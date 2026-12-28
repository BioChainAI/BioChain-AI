# Cleanup Links

**One bag of trash = one Cleanup Link.** Pick up litter, bag it, photograph the bags, post the photo
publicly on Instagram and tag **@ebayednoob_ai** or **@_ali.novruzov** (Mycelic Labs) in the photo. Every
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
| [`../src/biomesh/cleanup-links.js`](../src/biomesh/cleanup-links.js) | Builds signed bind and spend requests in the browser |
| [`../.github/workflows/cleanup-requests.yml`](../.github/workflows/cleanup-requests.yml) | Verifies a request from the issue form and opens a pull request |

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

## Using Links on a biochain, safely

Only the reviewed nightly run creates Links, and only from counted bags, so the supply always
equals verified cleanup. Using them takes two steps, and both are signed by the holder's own
BioChain AI signing key (the same ECDSA P-256 attestation/1 blocks that certify biochains):

1. **Bind.** In the console the holder builds a bind request (`makeBindRequest` in
   [`src/biomesh/cleanup-links.js`](../src/biomesh/cleanup-links.js)). It signs
   `CLEANUP-BIND/1|chain|username|identityId|keyId` and shows a code like `BIOCHAIN-1A2B3C4D5E`.
   The holder comments that code on one of our recent Instagram posts from the account they are
   binding, then pastes the request into the **Cleanup Links request** issue form. The workflow
   finds the comment through the Instagram API, which proves they control the username.
2. **Spend.** The holder builds a spend request (`makeSpendRequest`) for N Links and one biochain
   id. It signs `CLEANUP-SPEND/1|chain|username|N|biochainId|nonce`, where the nonce is their next
   spend number (`holderState` reads it from the ledger). They paste it into the same issue form.

[`cleanup-requests.yml`](../.github/workflows/cleanup-requests.yml) verifies the request and opens
a pull request; it is applied when a maintainer merges. What this stops:

| Attack | What refuses it |
| --- | --- |
| Spending someone else's Links | The spend must be signed by the key bound to that username |
| Binding someone else's username | The bind code must be commented by that Instagram account |
| Replaying a spend | Each spend must carry the holder's next nonce, so a copy is refused |
| Moving a spend to another biochain or amount | Biochain id and amount are inside the signed content |
| Spending more than you have | The verifier checks the balance at every entry |
| Editing history | The SHA3 hash chain and Merkle root |
| Leaking the Firebase uid | Requests drop `ownerUid`; the ledger keeps only the public key and signature |

Anyone can re-check every signature offline: `protocol/cleanup_links.py` verifies P-256 in pure
Python, and its self-test checks the browser's golden signature (35 checks). A lost or revoked key
is replaced by binding again with a new key and a new comment.

**Still to do before users can click through it:** a "Cleanup Links" panel in the Operations
Console that calls `makeBindRequest` / `makeSpendRequest` with `signWithKey`, and a check in
`growBiochain` that a simulation's gas spend exists in the merged ledger before it runs.

## Rules the ledger enforces

`protocol/cleanup_links.py verify` refuses a ledger that breaks any of these, and CI runs it:

- **1 bag = 1 Link,** 1 to 10 bags per post, at most 20 Links per person per posting day.
- **One post, one mint.** The same post (by media id) or the same image bytes can never mint twice,
  even when a post tags both accounts. A photo within 6 bits of an earlier one is held for a human.
- **The post must tag one of our accounts,** and our own accounts can never mint Links.
- **Only the holder spends.** A spend needs a valid signature by the holder's bound key, the
  holder's next nonce, and no more Links than they hold.
- **Append-only.** Each entry stores the SHA3-256 of the one before it, and the root is a Merkle
  root over all of them. Raising an old count, deleting a spend or reordering breaks the chain.
- **Hashes only.** No photo, URL, caption or media id is stored in the ledger. The holder is the
  public Instagram username that posted the photo.

## Why SHA3, and what "quantum forward" means here

The chain uses only hashes (SHA3-256), no RSA or elliptic-curve signatures, so nothing in it is
broken by Shor's algorithm. Grover's search halves a hash's preimage strength, which leaves 128
bits for SHA3-256. The next step is to sign each merged root with a post-quantum signature
(ML-DSA, FIPS 204) and to timestamp it (for example with OpenTimestamps); both belong to the
genesis key ceremony and are not done yet. Each entry also carries a 64-bit SHDCCP-EINSTEIN-2 tile
(Form 2, CRT core = serial, `stream_slot` 4 for mint, 5 for spend) as its routing label. It is
layout 1 of the [twelve default kernel layouts](https://github.com/BioChainAI/SHD-CCP/blob/main/SHD-CCP_Kernel_Ontology/00_Ontology_Core/default_layouts.md).

## One-time setup

- [x] @ebayednoob_ai is a Creator account connected to a Facebook Page.
- [ ] @_ali.novruzov (Mycelic Labs) is in `accounts.json` and the ledger. It also has to be a
      professional (Business or Creator) account connected to a Facebook Page. Until its secrets
      are set, the runs skip it with a warning.
- [ ] In the Meta app, add the use case **Manage messaging and content on Instagram** and choose
      **API setup with Facebook Login** (the code calls `graph.facebook.com`). Add the permissions
      **instagram_basic**, **instagram_manage_comments** and **pages_read_engagement**, which the
      [tags endpoint](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/tags)
      lists; comments are read for bind proofs. Add both Instagram accounts as app roles (testers).
      Accounts you own or manage can work in development mode with Standard Access, so app review
      is only needed if the app ever reads accounts you don't manage.
- [ ] Get each account's Instagram user id and a long-lived access token. Long-lived tokens expire
      after about 60 days, so set a reminder to refresh them.
- [x] Repository secrets `IG_USER_ID_EBAYEDNOOB_AI` and `IG_TOKEN_EBAYEDNOOB_AI`. The workflows read
      repository secrets; copies kept as environment secrets are only used by a job that names
      that environment, so they are not needed here.
- [ ] Repository secret `ANTHROPIC_API_KEY`. Until it is set, the nightly run sends every post to
      the human queue instead of counting bags.
- [ ] Repository secrets `IG_USER_ID_ALI_NOVRUZOV` and `IG_TOKEN_ALI_NOVRUZOV`. Until they are set,
      the runs skip @_ali.novruzov with a warning.
- [ ] Create the label `cleanup-request`.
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
