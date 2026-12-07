// Replays the Python cases in the JS engine and compares summaries.
import { readFileSync } from "node:fs";
import "../web/engine.js";
const { Sim } = globalThis.TokenTuner;
const cases = JSON.parse(readFileSync(process.argv[2], "utf8"));
const close = (a, b) => a === b || (typeof a === "number" && typeof b === "number" && Math.abs(a - b) <= 1e-9 * Math.max(1, Math.abs(a), Math.abs(b)));
let fail = 0;
function cmp(path, a, b) {
  if (a && typeof a === "object") { for (const k of new Set([...Object.keys(a), ...Object.keys(b || {})])) cmp(`${path}.${k}`, a[k], b?.[k]); return; }
  if (!close(a, b)) { fail++; if (fail < 20) console.log("MISMATCH", path, "py=", a, "js=", b); }
}
cases.forEach((c, i) => cmp(`case${i}`, c.summary, new Sim(c.cfg).run().summary()));
console.log(fail ? `${fail} mismatches` : `parity OK across ${cases.length} cases`);
process.exit(fail ? 1 : 0);
