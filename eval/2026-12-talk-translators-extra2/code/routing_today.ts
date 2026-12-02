// Today's Talk translator for each direction, from lithos-server main (read only): autoPlan (src/routes/plan.ts) at
// Standard and Private, mode "talk", every test route runnable, Soniox off and on; who goes in front of sol
// (src/terra.ts frontFor: terra, gpt-6.2-sol or none); and the rule's sets (src/testroutes.ts ruleGemmaTranslates,
// GEMMA_INTO_ENGLISH, gemmaOutOfEnglish). "first": the translator that answers first (the front where the plan ends on sol).
//   esbuild routing_today.ts --bundle --platform=node --format=cjs --alias:cloudflare:workers=STUB --outfile=OUT/r.cjs
//   node OUT/r.cjs OUT.json
import fs from "node:fs";
import { autoPlan } from "../../../../lithos-server/src/routes/plan";
import { TEST_ROUTES, GEMMA_INTO_ENGLISH, gemmaOutOfEnglish, ruleGemmaTranslates, gemmaTranslates, SOL_OUT_OF_ENGLISH } from "../../../../lithos-server/src/testroutes";
import { frontFor } from "../../../../lithos-server/src/terra";

const LANGS = ["sq", "zh-Hant", "bn-BD"];
const base = (c: string) => c.toLowerCase().split(/[-_]/)[0]!;
const out: Record<string, unknown> = {};
for (const lang of LANGS) {
  for (const [dir, src, tgt] of [["x-en", lang, "en"], ["en-x", "en", lang]] as const) {
    const front = frontFor(src, tgt);
    const row: Record<string, unknown> = {
      front, gemmaRule: ruleGemmaTranslates("hybrid-gemma", src, tgt), gemmaLive: gemmaTranslates("hybrid-gemma", src, tgt),
      inGemmaIntoEnglish: dir === "x-en" ? GEMMA_INTO_ENGLISH.has(base(lang)) : null,
      gemmaOutOfEnglish: dir === "en-x" ? gemmaOutOfEnglish(lang) : null, inSolOutOfEnglish: dir === "en-x" ? SOL_OUT_OF_ENGLISH.has(base(lang)) : null,
    };
    for (const privacy of ["standard", "private"] as const) for (const soniox of [false, true]) {
      const d = autoPlan({ source: src, target: tgt, mode: "talk", privacy, routes: TEST_ROUTES, soniox }).direction;
      const first = d.translator === "sol" && front ? front : d.translator;
      row[`${privacy}${soniox ? "_soniox" : ""}`] = { route: d.route, translator: d.translator, first, hosts: d.translatorHosts, origin: d.origin, reason: d.reason.slice(0, 200) };
    }
    out[`${lang}|${dir}`] = row;
  }
}
fs.writeFileSync(process.argv[2]!, JSON.stringify(out, null, 1));
for (const [k, v] of Object.entries(out) as [string, any][])
  console.log(k, "| std:", v.standard.route, v.standard.translator, "first", v.standard.first, "| priv first", v.private.first, "| soniox first", v.standard_soniox.first, "| front", v.front, "| reason:", v.standard.reason.slice(0, 90));
