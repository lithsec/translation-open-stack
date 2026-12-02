// Today's Talk translator for each direction, from lithos-server main (read only): autoPlan (src/routes/plan.ts) at
// Standard, mode "talk", every test route runnable, Soniox off, and whether terra goes in front of sol (src/terra.ts
// terraDirection). "first": the translator that answers first (terra where the plan ends on sol and terra leads).
//   esbuild routing_today.ts --bundle --platform=node --format=cjs --alias:cloudflare:workers=STUB --outfile=OUT/r.cjs
//   node OUT/r.cjs ITEMS_JSON OUT.json      (ITEMS_JSON: ../2026-12-talk-translators/items.json, its language codes)
import fs from "node:fs";
import { autoPlan } from "../../../../lithos-server/src/routes/plan";
import { TEST_ROUTES } from "../../../../lithos-server/src/testroutes";
import { terraDirection } from "../../../../lithos-server/src/terra";

const langs = Object.keys(JSON.parse(fs.readFileSync(process.argv[2]!, "utf8")));
const out: Record<string, unknown> = {};
for (const lang of langs) {
  for (const [dir, src, tgt] of [["x-en", lang, "en"], ["en-x", "en", lang]] as const) {
    const row: Record<string, unknown> = { terraFirst: terraDirection(src, tgt) };
    for (const privacy of ["standard", "private"] as const) {
      const d = autoPlan({ source: src, target: tgt, mode: "talk", privacy, routes: TEST_ROUTES, soniox: false }).direction;
      const first = d.translator === "sol" && terraDirection(src, tgt) ? "terra" : d.translator;
      row[privacy] = { route: d.route, translator: d.translator, first, hosts: d.translatorHosts, origin: d.origin, reason: d.reason.slice(0, 200) };
    }
    out[`${lang}|${dir}`] = row;
  }
}
fs.writeFileSync(process.argv[3]!, JSON.stringify(out, null, 1));
