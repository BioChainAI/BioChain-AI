# Scripture geometry explorer (root copy)

A first-person 3D hall that introduces how written language can be drawn as geometry, built for people and AI agents
to use together. Six stations go from a letter to the whole canon:

1. **Letters become points.** The Hebrew or Greek alphabet as a ring; height is each letter's standard numeric value.
2. **Words become paths.** A word is a path of arcs between its letters (type, click letters, or hear it).
3. **Verses become addresses.** A verse as a 64-bit tile (BIBLE-VERSE-1 fields, Form 0x5 at bits 60–63 per D1)
   and as a point in the space of its three CRT remainders.
4. **Books become journeys.** The 89 Abrahamic Cube placements, each book at its two addresses with the certificate
   γ between them, checked live.
5. **Records take one of five shapes.** The five canonical modes as the five Platonic solids, with each default
   kernel's bit layout.
6. **Two minds, one anchor.** What a person sees and what an agent reads meet at the same 48-bit verse key.

Every exhibit is given three ways at once: **See** (shape, place and colour, with shape repeating what colour says),
**Read** (plain sentences, mirrored to screen readers) and **Structure** (the SHD-CCP record). Calibrate offers
colour-blind-safe, high-contrast and monochrome palettes, reduced motion, large text, sound and a text-only mode.
Agents read the manifest in `#shdccp-explorer-manifest` or call `window.SHDCCP_EXPLORER`
(`describe`, `stations`, `focus`, `verseTile`, `decodeTile`, `book`, `word`, `calibrate`, `match`).

Status: an introduction built on draft proposals. Each claim carries its epistemic tag, and no shape certifies a
meaning. The verse tile layout below the Form ID is provisional until the BIBLE-VERSE-1 re-layout (D1 migration
step 2) lands.

Live: <https://biochainai.github.io/BioChain-AI/scripture-geometry-explorer/>

## Versioning: this folder is the root

| File | Role |
| :--- | :--- |
| `index.html` | The explorer, one self-contained page. Its version is stamped in its manifest. |
| `VERSION.json` | The version ledger, newest first: each version's files with SHA-256, what changed, its parent version, and the sources it was built from (repository, commit, path, SHA-256). |
| `verify.mjs` | Checks the files against the ledger (`node verify.mjs`). The same script runs in every copy. |

Two byte-for-byte copies are pinned to this ledger by content:

| Copy | Folder | Pin |
| :--- | :--- | :--- |
| BioChainAI/SHD-CCP | `scripture-geometry-explorer/` | `VENDOR.json` |
| BioChainAI/Ebayednoob | `Pages/Abrahamic Cube/scripture/explorer/` | `VENDOR.json` |

A copy's `VENDOR.json` names its version and the SHA-256 of each file; `node verify.mjs --online` in a copy checks that
the root ledger lists that version with the same hashes.

To release a new version: change `index.html` here, stamp the new version in its manifest (and in
`SHDCCP_EXPLORER.version` and the Calibrate line), add a ledger entry with the new hashes and sources, run
`node verify.mjs`, then copy `index.html` and `verify.mjs` into each copy and update its `VENDOR.json`.
