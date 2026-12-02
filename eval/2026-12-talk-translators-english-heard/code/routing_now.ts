// Talk's plan today for every en→x direction, from lithos-server (read only): autoPlan (src/routes/plan.ts) at
// Standard, mode "talk", every test route runnable, with Soniox off and on; who hears the English speaker
// (direction.hear), the plan's translator, and the translator that answers first (src/terra.ts frontFor: terra or
// gpt-6.2-sol in front of sol). Also the into-English direction's recogniser for English, for comparison.
//   esbuild routing_now.ts --bundle --platform=node --format=cjs --alias:cloudflare:workers=STUB --outfile=OUT/r.cjs
//   node OUT/r.cjs ITEMS_JSON OUT.json      (ITEMS_JSON: ../2026-12-talk-translators-100/items.json)
import fs from "node:fs";
import { autoPlan } from "../../../../lithos-server/src/routes/plan";
import { TEST_ROUTES } from "../../../../lithos-server/src/testroutes";
import { frontFor } from "../../../../lithos-server/src/terra";

const langs = Object.keys(JSON.parse(fs.readFileSync(process.argv[2]!, "utf8")));
const out: Record<string, unknown> = {};
for (const lang of langs) {
  const row: Record<string, unknown> = { front: frontFor("en", lang) };
  for (const soniox of [false, true]) {
    const p = autoPlan({ source: "en", target: lang, mode: "talk", privacy: "standard", routes: TEST_ROUTES, soniox });
    const d = p.direction;
    const first = d.translator === "sol" && frontFor("en", lang) ? frontFor("en", lang) : d.translator;
    row[soniox ? "sonioxOn" : "sonioxOff"] = { route: d.route, hearEnglish: p.hearing["en"] ?? d.hear, hearOther: p.hearing[lang] ?? null, translator: d.translator, first, hosts: d.translatorHosts, reason: d.reason.slice(0, 240) };
  }
  out[lang] = row;
}
fs.writeFileSync(process.argv[3]!, JSON.stringify(out, null, 1));
