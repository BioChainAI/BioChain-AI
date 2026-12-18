# Sponsor Ledger

The sponsor ledger records every GitHub Sponsors event for BioChain AI: each sponsorship that starts, changes tier,
ends or is refunded. It sits beside the [Founder Link registry](../founders/README.md) and uses the same append-only
hash chain, so any sponsor can be traced from their first event to today and linked to their Founder Link.

- **Sponsor:** [github.com/sponsors/BioChainAI](https://github.com/sponsors/BioChainAI), or the **Sponsor** button on
  the repository (`.github/FUNDING.yml`) and on every page of the BioChain AI and SHD-CCP sites
  (`tools/sponsor_button.py`).
- **See and verify:** [biochainai.github.io/BioChain-AI/sponsors/](https://biochainai.github.io/BioChain-AI/sponsors/)
  downloads `ledger.json` and `founders/registry.json` and checks every link and root in the browser.
- **Code:** `protocol/sponsor_ledger.py` (pure standard library; `python3 -B -I protocol/sponsor_ledger.py` runs its
  self-test, and CI runs it with the other protocol self-tests).

## How it fills up

1. Once a day the **Sponsor Ledger** workflow (`.github/workflows/sponsor-ledger.yml`) asks the GitHub GraphQL API for
   every Sponsors activity of `BioChainAI` (new sponsorship, tier change, cancellation, refund), oldest first.
2. Events already in the ledger are skipped: each carries a keyed reference to GitHub's activity, so nothing is
   counted twice and the sync can safely run again.
3. New events are appended, the chain is verified, and the workflow opens or refreshes one pull request on the branch
   `sponsor-ledger/sync`, with a table of every sponsor in its description. A maintainer reviews and merges it.

You can also run it by hand from the Actions tab (**Run workflow**). A sponsorship that came another way is added on
your own machine and merged through a pull request:

```bash
export SPONSOR_LEDGER_KEY=…   # the same value as the Actions secret
python3 -B -I protocol/sponsor_ledger.py add --ledger sponsors/ledger.json --registry founders/registry.json \
    --action NEW --cadence one-time --usd 100 --handle their-handle [--private] --via other
```

## Tracing a sponsor

```bash
python3 -B -I protocol/sponsor_ledger.py report --ledger sponsors/ledger.json --registry founders/registry.json
```

prints one line per sponsor: when they started, their current level and cadence, whether they are active, ended or
refunded, their Founder Link serial, and the sequence numbers of all their events. It ends with the sponsors who gave
a one-time sponsorship of $10 or more but have not claimed a Founder Link yet, so a maintainer can invite them.
`verify` checks the chain and that every Founder Link serial in it matches the registry.

## What an event stores (SPONSOR-LEDGER-1, draft)

| Field | Meaning |
| --- | --- |
| `seq` | 1, 2, 3, … in the order events were recorded |
| `date` | Date of the GitHub event, `YYYY-MM-DD` |
| `action` | `NEW`, `TIER_CHANGE`, `CANCELLED` or `REFUND` |
| `cadence` | `monthly` or `one-time` |
| `level` | The tier's public price in a bucket: `SUPPORTER` under $10, then the Founder Link tiers `FOUNDING` ($10), `SILVER` ($50), `GOLD` ($100), `LEGACY` ($500+) |
| `prev_level` | For a tier change, the level before it |
| `sponsor` | `{"kind":"github","handle":…,"account":"user"/"org"}` for a public sponsor, `{"kind":"pseudonym","id":…}` for a private one |
| `via` | `github-sponsors`, `patreon` or `other` |
| `ref` | Keyed reference to the GitHub event, so it is recorded once |
| `founder_serial` | The sponsor's public Founder Link serial when they had one at the time, or `null` |
| `prev` | SHA-256 of the previous event (64 zeros for #1) |
| `tile` | 64-bit SHDCCP-EINSTEIN-1 label: Form 2, CRT core = `seq`, `stream_slot` = level code, `scale_reg` = action code |

The ledger never stores an amount, email, address, payment id or GitHub node id: the schema rejects any other field.
The level is a bucket, not the amount. Hashing is the same as the Founder Link registry: `leaf = SHA-256(0x00 ‖
canonical JSON)`, each `prev` is the leaf before it, and `root` is the Merkle root of all leaves.

## Privacy

- A sponsor whose sponsorship is **public** on GitHub is recorded by handle. GitHub already shows them on the
  Sponsors page.
- A **private** sponsor, or an account that was deleted, is recorded only as a pseudonym:
  `HMAC-SHA256(SPONSOR_LEDGER_KEY, handle)`, cut to 128 bits. The same sponsor always gets the same pseudonym, so their
  history still links up, but nobody without the key can tell who it is.
- The privacy used is the sponsor's privacy at sync time. If someone who was public asks to be removed, the only way
  to remove their handle from an append-only chain is to start a new ledger; do that in a reviewed pull request and
  say why in it.

## One-time setup

- [ ] Create a classic personal access token **on the BioChainAI account** with the `read:user` scope (add `read:org`
      if BioChainAI is an organization). Only the sponsored account's own token can see private sponsors. Save it as
      the repository secret `SPONSORS_TOKEN`.
- [ ] Run `openssl rand -hex 32` and save the output as the repository secret `SPONSOR_LEDGER_KEY`. Keep a copy in
      your password manager. Never change it: a new key gives every private sponsor a new pseudonym.
- [ ] Settings › Actions › General: **Allow GitHub Actions to create and approve pull requests** (also needed by
      Founder Links).
- [ ] Settings › General › Features: tick **Sponsorships** on BioChain-AI and SHD-CCP so the Sponsor button shows.
- [ ] Run the workflow once from the Actions tab to backfill every past sponsorship.

Until both secrets exist, the daily run only prints a notice.

## Limits

- Pull requests opened by the workflow do not start other workflows (GitHub's rule for its own token), so the
  ledger is verified inside the Sponsor Ledger run itself before it pushes.
- The hash chain proves the file is self-consistent; the reviewed history on a protected `main` proves it was not
  rewritten. Timestamping each new root, and writing the final root into the genesis block at launch, makes that
  independently checkable, as for Founder Links.
- The tile follows the Founder Link layout (SHDCCP-EINSTEIN-1, Form ID at bits 40–43). If both move to the D1
  layout (Form ID at bits 60–63), they move together.
