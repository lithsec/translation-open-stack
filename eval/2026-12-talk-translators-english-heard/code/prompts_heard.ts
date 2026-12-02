// #108's prompts.ts (../../2026-12-talk-translators/code/prompts.ts), en→x only, with what Azure heard from the FLEURS
// English recording as the text to translate instead of the FLEURS English text. Every body is built by production's
// code (bundled; the repos are read only): Talk's speechPrompt, gemmaBody, solRequest, foundryPairFields, and Live
// Translation's openRouterSolBody for terra (gpt-6.2-sol takes terra's body with its model, as #113's run.ts does).
// With CLEAN=1 it builds the same rows from the FLEURS English instead: a check that the bodies equal #113's.
//   esbuild prompts_heard.ts --bundle --platform=node --format=cjs --outfile=OUT/prompts.cjs; node OUT/prompts.cjs ITEMS OUT
import fs from "node:fs";
import { speechPrompt } from "../../../../lithos-server/src/standard";
import { gemmaBody } from "../../../../lithos-server/src/gemma";
import { solRequest } from "../../../../lithos-server/src/sol";
import { foundryPairFields } from "../../../../lithos-server/src/foundry-effort";
import { openRouterSolBody } from "../../../../live-translation/src/main/providers/openrouter";

const [items, out] = [process.argv[2]!, process.argv[3]!];
const env = { BEDROCK_API_KEY: "x", OPENROUTER_API_KEY: "x" } as unknown as Env; // only which hosts exist; no key leaves here
const rows: unknown[] = [];
for (const it of JSON.parse(fs.readFileSync(items, "utf8")) as { lang: string; id: number; heard_en: string; ref_en: string }[]) {
  const text = process.env.CLEAN === "1" ? it.ref_en : it.heard_en;
  const [source, target] = ["en", it.lang];
  const p = speechPrompt(text, target, source, []);
  rows.push({
    key: `${it.lang}|en-x|${it.id}`, lang: it.lang, dir: "en-x", id: it.id, source, target,
    gemma_bedrock: gemmaBody(env, "bedrock", p),
    gemma_openrouter: gemmaBody(env, "openrouter", p),
    sol_foundry: { ...foundryPairFields(source, target, "gpt-6-sol-us"), messages: [{ role: "system", content: p.system }, { role: "user", content: p.user }] },
    sol_openrouter: solRequest(env, text, target, source, []),
    terra: openRouterSolBody("openai/gpt-6.1-terra", p),
  });
}
fs.writeFileSync(`${out}/requests.json`, JSON.stringify(rows));
console.log(rows.length, "requests");
