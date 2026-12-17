// Sealed invites: no Discord invite link appears as plain text in the site's files. The developer-hub gate
// (src/util/devhub-gate.js) keeps each invite sealed in its page, so crawlers that harvest invite links from page
// source or from the repository find none; tools/seal-invite.mjs seals a new one.
import { pathToFileURL } from "node:url";
import { webFiles, read, lineOf, report } from "./files.mjs";

const PLAIN_INVITE = /\bdiscord(?:\.gg|app\.com\/invite|\.com\/invite)\/[A-Za-z0-9-]+/gi;

export function check() {
  const problems = [];
  for (const f of webFiles([".html", ".js", ".mjs", ".md", ".json", ".yml", ".txt"])) {
    const text = read(f);
    for (const m of text.matchAll(PLAIN_INVITE))
      problems.push(`${f}:${lineOf(text, m.index)}: a Discord invite in plain text; seal it with tools/seal-invite.mjs and mount it with data-devhub-gate`);
  }
  return problems;
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) process.exit(report("sealed invites", check()) ? 0 : 1);
