// Today's routing for every direction, from the production code (read only): Talk's Gemma-or-sol choice on its Gemma
// routes (lithos-server src/testroutes.ts ruleGemmaTranslates = the owner's rule's table; gemmaTranslates = as it runs,
// the owner's English into French on Gemma included), and Live Translation's terra directions (src/shared/terra.ts).
//   esbuild routing.ts --bundle --platform=node --format=cjs --outfile=OUT/routing.cjs; node OUT/routing.cjs PICKS OUT
import fs from "node:fs";
import { gemmaTranslates, ruleGemmaTranslates } from "../../../../lithos-server/src/testroutes";
import { terraPair } from "../../../../live-translation/src/shared/terra";

const picks = JSON.parse(fs.readFileSync(process.argv[2]!, "utf8")) as Record<string, unknown>;
const out: Record<string, unknown> = {};
for (const lang of Object.keys(picks)) {
  for (const [dir, src, tgt] of [["x-en", lang, "en"], ["en-x", "en", lang]] as const) {
    const row: Record<string, unknown> = {};
    for (const route of ["hybrid-gemma", "mai-gemma"] as const) {
      row[route] = { rule: ruleGemmaTranslates(route, src, tgt) ? "gemma" : "sol", live: gemmaTranslates(route, src, tgt) ? "gemma" : "sol" };
    }
    row.ltTerra = terraPair(src, tgt);
    out[`${lang}|${dir}`] = row;
  }
}
fs.writeFileSync(process.argv[3]!, JSON.stringify(out, null, 0));
console.log(Object.keys(out).length, "directions");
