// The offline static guards, in one run (CI job "static").
import { report } from "./files.mjs";
import * as storage from "./storage-policy.mjs";
import * as audit from "./audit-kinds.mjs";
import * as cdn from "./cdn-pins.mjs";
import * as invites from "./sealed-invites.mjs";

const results = [
  report("storage policy", storage.check()),
  report("audit-log kinds", audit.check()),
  report("CDN pins", cdn.check()),
  report("sealed invites", invites.check()),
];
process.exit(results.every(Boolean) ? 0 : 1);
