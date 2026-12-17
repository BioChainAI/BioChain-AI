# BioChain AI · SHD-CCP architecture visualizer (root copy)

An interactive page that shows how BioChain AI and the SHD-CCP data protocol fit together: two agents start from
the same 64-bit seed, and only the rule travels between them. Agent A (the encoder) runs a rule on its seed and
sends it across the channel as an 8-byte delta opcode. Agent B (the decoder) holds the same seed, replays the rule
when the packet arrives, and ends in the same state.

What the page offers:

- **3D stage** (three.js). Each seed is 8 octants of 8 codon cubes, 64 in all, with the channel between the two
  seeds. Drag to orbit; scroll or pinch to zoom. **Dual-Agent Sync** shows both agents; **Deep Seed Focus** shows
  Agent A's seed up close.
- **Rule engine.** Five rules change the seed's geometry and its codon word, and each sends one delta packet:
  Origami Fold X (`0x01`), Origami Fold Y (`0x02`), Chiral Twist (`0x04`), Tesseract Unfold (`0x08`) and
  Fractal sech(x) (`0x10`). **Auto-Transmit Sequence** runs them in a loop; **Reset Seed** returns to the ground seed.
- **64-bit codon register.** The word as an 8×8 grid of bits: click a bit to toggle it and send a delta (`0x40`),
  or **Mutate Seed** for a random word (`0x7F`).
- **Delta compression telemetry**, the **hyperbolic secant resonance** oscilloscope, the **delta change-log**
  (**Copy Log** copies it) and a five-step **Explainer Tour**.

Status: an illustration. The telemetry figures come from display formulas in the page, not from measurements of
SHD-CCP. "Unfolded context" is 64 KB × 2.35^(depth − 1), where depth is a weighted sum of the rule settings; the
compression ratio divides that by the bytes sent; and the Q-factor is a linear function of the depth and the
fractal level. The codon word, its bit masks and the opcodes are the page's own. They are not an RFC 01 tile
layout, a Form ID assignment (SHD-CCP decision D1) or a `shdccp/2` stream packet (RFC 07).

The page loads Tailwind CSS (the Play CDN), three.js r128 (cdnjs) and Google Fonts at run time. If three.js cannot
load, the page's script does not start.

Live: <https://biochainai.github.io/BioChain-AI/biochain-shd-ccp-visualizer/>

## Versioning: this folder is the root

| File | Role |
| :--- | :--- |
| `index.html` | The visualizer, one self-contained page. Its version is stamped in its manifest, `#shdccp-visualizer-manifest`. |
| `VERSION.json` | The version ledger, newest first: each version's files with SHA-256, what changed, its parent version, and the sources it was built from. |
| `verify.mjs` | Checks the files against the ledger (`node verify.mjs`). The same script runs in every copy. |

One byte-for-byte copy is pinned to this ledger by content:

| Copy | Folder | Pin |
| :--- | :--- | :--- |
| BioChainAI/SHD-CCP | `biochain-shd-ccp-visualizer/` | `VENDOR.json` |

The copy's `VENDOR.json` names its version and the SHA-256 of each file; `node verify.mjs --online` in the copy
checks that the root ledger lists that version with the same hashes.

To release a new version: change `index.html` here, stamp the new version in its manifest, add a ledger entry with
the new hashes and sources, run `node verify.mjs`, then copy `index.html` and `verify.mjs` into the copy and update
its `VENDOR.json`.
