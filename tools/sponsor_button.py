#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Schism-Labs-AI. See NOTICE.
"""
Puts the "Sponsor BioChain AI" button on every page of this GitHub Pages site, and checks it is there.

The button is a plain link to https://github.com/sponsors/BioChainAI, the same target as the Sponsor
button that .github/FUNDING.yml shows on the repository. It loads nothing from another site (no
iframe, no script, no font), so it works offline, sets no cookie and cannot be blocked by a page's
CSP. It sits bottom-right, is hidden when printing, and shrinks to a heart on narrow screens.

    python3 -B -I tools/sponsor_button.py           # insert or refresh the button on every page
    python3 -B -I tools/sponsor_button.py --check   # CI: fail if a page lacks it or has an old copy

A page is every git-tracked .html file with a </body> tag. The block sits between the
sponsor-button:start and sponsor-button:end markers just before </body>; rerunning replaces it,
so edit BLOCK here and rerun to change the button everywhere. Pages generated from a template
(SHD-CCP manual/*.html) get it from the template: run the generator after this script.
Pure standard library. The same file is in BioChainAI/BioChain-AI and BioChainAI/SHD-CCP.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

SPONSOR_URL = "https://github.com/sponsors/BioChainAI"
START = "<!-- sponsor-button:start (tools/sponsor_button.py; edit there, not here) -->"
END = "<!-- sponsor-button:end -->"

# No "$" anywhere: SHD-CCP's manual template is a string.Template.
BLOCK = START + """
<style>
.bcai-sponsor-btn{position:fixed!important;right:16px;bottom:16px;z-index:2147483000;display:inline-flex!important;align-items:center;gap:6px;margin:0;padding:6px 12px;border:1px solid #d0d7de;border-radius:999px;background:#ffffff;color:#24292f!important;font:600 13px/1.25 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;letter-spacing:0;text-decoration:none!important;box-shadow:0 2px 8px rgba(0,0,0,.18);opacity:.92;transition:opacity .15s,transform .15s}
.bcai-sponsor-btn:hover,.bcai-sponsor-btn:focus-visible{opacity:1;transform:translateY(-1px);border-color:#bf3989}
.bcai-sponsor-btn:focus-visible{outline:2px solid #bf3989;outline-offset:2px}
.bcai-sponsor-btn svg{width:16px;height:16px;flex:none;fill:#bf3989}
@media (max-width:480px){.bcai-sponsor-btn{padding:8px}.bcai-sponsor-btn span{display:none}}
@media print{.bcai-sponsor-btn{display:none!important}}
</style>
<a class="bcai-sponsor-btn" href=\"""" + SPONSOR_URL + """\" target="_blank" rel="noopener" title="Sponsor BioChain AI on GitHub Sponsors" aria-label="Sponsor BioChain AI on GitHub Sponsors (opens in a new tab)"><svg viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="M8 14.25.345 6.73A4.25 4.25 0 0 1 6.355.72L8 2.367 9.645.72a4.25 4.25 0 0 1 6.01 6.01L8 14.25Z"/></svg><span>Sponsor</span></a>
""" + END

BLOCK_RE = re.compile(re.escape("<!-- sponsor-button:start") + r".*?" + re.escape(END), re.S)
BODY_RE = re.compile(r"</body\s*>", re.I)

ROOT = Path(__file__).resolve().parents[1]
# Fragments and copies that are not pages of this site.
SKIP_PREFIXES = ("node_modules/", "manual/chapters/")


def pages():
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--", "*.html"],
                         check=True, capture_output=True).stdout.decode("utf-8")
    for rel in sorted(p for p in out.split("\0") if p):
        if rel.startswith(SKIP_PREFIXES):
            continue
        text = (ROOT / rel).read_text(encoding="utf-8")
        if BODY_RE.search(text):
            yield rel, text


def with_button(text):
    text = BLOCK_RE.sub("", text)
    # strip the blank line a previous insert left behind, then insert before the last </body>
    last = list(BODY_RE.finditer(text))[-1]
    head = text[:last.start()].rstrip(" \t")
    if not head.endswith("\n"):
        head += "\n"
    return head + BLOCK + "\n" + text[last.start():]


def main(argv):
    ap = argparse.ArgumentParser(prog="sponsor_button.py")
    ap.add_argument("--check", action="store_true", help="only report pages that need the button")
    args = ap.parse_args(argv)
    stale, changed, total = [], [], 0
    for rel, text in pages():
        total += 1
        blocks = BLOCK_RE.findall(text)
        if len(blocks) == 1 and blocks[0] == BLOCK:
            continue
        if args.check:
            stale.append(rel)
            continue
        (ROOT / rel).write_text(with_button(text), encoding="utf-8")
        changed.append(rel)
    if args.check:
        for rel in stale:
            print("  ✗ %s: missing or outdated sponsor button" % rel)
        print("sponsor button: %s (%d page(s))" % ("ok" if not stale else "%d problem(s)" % len(stale), total))
        if stale:
            print("  fix: python3 -B -I tools/sponsor_button.py", file=sys.stderr)
        return 1 if stale else 0
    print("sponsor button: updated %d of %d page(s)" % (len(changed), total))
    for rel in changed:
        print("  + " + rel)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
