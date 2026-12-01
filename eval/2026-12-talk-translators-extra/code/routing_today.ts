// Today's Talk plan for each direction, from lithos-server main (read only): autoPlan (src/routes/plan.ts) at
// Standard and Private, mode "talk", every test route runnable, Soniox off; and whether terra goes in front of sol
// (src/terra.ts terraDirection; Talk's switch TALK_TERRA on, an OpenRouter key set).
//   esbuild routing_today.ts --bundle --platform=node --format=cjs --outfile=OUT/routing_today.cjs; node OUT/routing_today.cjs OUT.json
import fs from "node:fs";
import { autoPlan } from "../../../../lithos-server/src/routes/plan";
import { TEST_ROUTES, gemmaTranslates, ruleGemmaTranslates } from "../../../../lithos-server/src/testroutes";
import { terraDirection } from "../../../../lithos-server/src/terra";

const LANGS = ["ht", "ak", "eu", "rw", "su", "si", "pt-PT"];
const out: Record<string, unknown> = {};
for (const lang of LANGS) {
  for (const [dir, src, tgt] of [["x-en", lang, "en"], ["en-x", "en", lang]] as const) {
    const row: Record<string, unknown> = { terraFirst: terraDirection(src, tgt), gemmaRule: ruleGemmaTranslates("hybrid-gemma", src, tgt), gemmaLive: gemmaTranslates("hybrid-gemma", src, tgt) };
    for (const privacy of ["standard", "private"] as const) {
      const p = autoPlan({ source: src, target: tgt, mode: "talk", privacy, routes: TEST_ROUTES, soniox: false });
      const d = p.direction;
      row[privacy] = { route: d.route, hear: d.hear, translator: d.translator, hosts: d.translatorHosts, origin: d.origin, reason: d.reason };
    }
    out[`${lang}|${dir}`] = row;
  }
}
fs.writeFileSync(process.argv[2]!, JSON.stringify(out, null, 1));
for (const [k, v] of Object.entries(out) as [string, any][])
  console.log(k, "| std:", v.standard.route, v.standard.translator, v.standard.hosts.join(">"), "| priv:", v.private.route, v.private.translator, v.private.hosts.join(">"), "| terraFirst", v.terraFirst);
