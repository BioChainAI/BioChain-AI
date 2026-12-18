# Founder Links

Founder Links thank the people who fund BioChain AI before its first validation biochain launches.
Each donation at a tier earns one numbered link in an append-only, hash-chained registry
(`registry.json`). The registry's root is planned to go into the Biochain genesis block, so every
founder is recorded at the start of the chain.

Every sponsorship, one-time or monthly, is also recorded in the [sponsor ledger](../sponsors/README.md), which links each
sponsor to their Founder Link and lists sponsors who qualify for one but have not claimed it.

## Tiers

| Donation | Link | What the supporter receives |
| --- | --- | --- |
| $10 | Founding Account Link | Founder Link #N on the first validation biochain (`biochain-validation-1`) and a founder badge on their BioChain AI identity |
| $50 | Silver Founder Link | Everything above, a silver ring on their identity, and their display name in the founders list |
| $100 | Gold Founding Link | Everything above, a gold ring, and early access to the Biochain testnet |
| $500 or more | Legacy Link | Everything above, a legacy ring, and their name in the genesis founders record |

A donation counts toward the highest tier whose minimum it meets: `python3 protocol/founder_links.py tier-for --usd 75` prints `SILVER`.

## What a Founder Link is, and is not

A Founder Link **is** a public, permanent thank-you record with a serial number, a tier and a date.

A Founder Link **is not** a coin, token, share, investment, vote, revenue share, or claim on any
future asset or allocation. It cannot be transferred or sold, and the registry stores no amounts.
These limits keep the program inside the
[GitHub Sponsors Additional Terms](https://docs.github.com/en/site-policy/github-terms/github-sponsors-additional-terms),
which prohibit using Sponsors for ICOs, utility tokens, other cryptocurrency, securities and
investment offers. Talk to a lawyer before changing any of them.

A Founder Link **never grants a platform role**. Roles (MEMBER, OPERATOR, ADMIN) come only from
`roleGrants` (`src/identity/access-control.js`). A BioChain AI account and all functional access stay
free for everyone. Tiers change recognition, never trust or permissions.

## How a supporter claims a link

1. Donate through [GitHub Sponsors](https://github.com/sponsors/BioChainAI) at one of the one-time tiers.
2. Open a **Claim a Founder Link** issue from the repository's issue form. The link goes to the
   GitHub account that opens the issue. Never post receipts, amounts or emails in the issue.
3. Wait for a maintainer. When the pull request that adds your link is merged, it is issued.

To stay private, or after donating another way, write to the maintainers instead of opening an
issue. They issue a **private link**: the registry stores only a salted SHA-256 commitment to your
handle, and you receive a one-time nonce that proves the link is yours.

## How a maintainer issues a link

**Public claim (issue form):**

1. Check the donation and its amount in the GitHub Sponsors dashboard.
2. On the claim issue, add exactly one tier label (`tier:founding`, `tier:silver`, `tier:gold`,
   `tier:legacy`), then add `founder-verified`.
3. The **Founder Links** workflow (`.github/workflows/founder-links.yml`) adds the entry, verifies the
   registry and opens a pull request. Review it and merge.

The workflow builds each pull request from the current `main`. When two claims are open at once,
merge one, then remove and re-add `founder-verified` on the other so it takes the next serial.

**Private or off-GitHub claim (your own machine):**

```bash
python3 -B -I protocol/founder_links.py add --registry founders/registry.json \
    --tier LEGACY --handle their-handle --private --source other
```

The nonce prints once to stderr. Send it to the supporter privately; it is stored nowhere.
Commit the registry change on a branch and merge it through a pull request.

## One-time setup

- [ ] Enable GitHub Sponsors for `BioChainAI` and publish four one-time tiers: $10, $50, $100, $500 (with custom amounts on).
- [ ] Create the labels `founder-claim`, `founder-verified`, `tier:founding`, `tier:silver`, `tier:gold`, `tier:legacy`.
- [ ] Settings › Actions › General: turn on **Allow GitHub Actions to create and approve pull requests**.
- [ ] Protect `main` so registry changes need a reviewed pull request.

## How the registry is secured

- **Append-only chain.** Each entry stores `prev`, the hash of the entry before it. Editing, reordering
  or removing an earlier entry breaks every later `prev` and the `root`. `protocol/founder_links.py`
  verifies this, and CI runs the check on every change.
- **History and timestamps.** The hash chain proves the file is self-consistent. What proves it was
  not rewritten wholesale is the reviewed git history on a protected branch. Timestamping each new
  `root` (for example with OpenTimestamps) and, at launch, writing the final root into the genesis
  block makes that history independently checkable.
- **No secrets in CI.** The workflow signs nothing and holds no keys. Signing the registry root
  belongs to the genesis key ceremony.
- **No personal data.** The schema allows only the fields below and rejects anything else.

## Entry format (FOUNDER-LINK-1, draft)

| Field | Meaning |
| --- | --- |
| `serial` | 1, 2, 3, … in issue order |
| `tier` | `FOUNDING`, `SILVER`, `GOLD` or `LEGACY` |
| `issued` | Date issued, `YYYY-MM-DD` |
| `chain` | `biochain-validation-1` |
| `holder` | `{"kind":"github","handle":…}` or `{"kind":"commitment","sha256":…}` |
| `display_name` | Shown only with the supporter's consent, or `null` |
| `identity_id` | Their BioChain AI identity, bound later, or `null` |
| `source` | `github-sponsors` or `other` |
| `prev` | SHA-256 of the previous entry (64 zeros for #1) |
| `tile` | 64-bit SHDCCP-EINSTEIN-1 tile: Form 2 CRT core = serial, `stream_slot` = tier code |

The tile uses the field layout of BioChainAI/SHD-CCP-core `spec/shdccp_einstein_v1.json`, the
same layout the BIBLE-VERSE-1 profile targets. Like a verse tile, it is a label for routing and
display; the SHA-256 chain and root authenticate.
