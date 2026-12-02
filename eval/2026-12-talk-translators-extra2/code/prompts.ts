// Builds every request body exactly as production does, by importing the production code (bundled with esbuild; the
// repos are read only). Talk (lithos-server): speechPrompt, gemmaBody, solRequest, foundryPairFields.
// Live Translation: openRouterSolBody (terra's body) and translateMessages (only to compare its prompt with Talk's).
//   esbuild prompts.ts --bundle --platform=node --format=esm --outfile=OUT/prompts.mjs; node OUT/prompts.mjs ITEMS OUT
import fs from "node:fs";
import { speechPrompt } from "../../../../lithos-server/src/standard";
import { gemmaBody, cleanGemma, OPENROUTER_HOSTS, BEDROCK_URL } from "../../../../lithos-server/src/gemma";
import { solRequest } from "../../../../lithos-server/src/sol";
import { foundryPairFields } from "../../../../lithos-server/src/foundry-effort";
import { openRouterSolBody } from "../../../../live-translation/src/main/providers/openrouter";
import { translateMessages } from "../../../../live-translation/src/main/providers/translate-common";

const [items, out] = [process.argv[2]!, process.argv[3]!];
const env = { BEDROCK_API_KEY: "x", OPENROUTER_API_KEY: "x" } as unknown as Env; // only which hosts exist; no key leaves here
const rows: unknown[] = [];
for (const it of JSON.parse(fs.readFileSync(items, "utf8")) as { lang: string; id: number; heard: string; ref_en: string }[]) {
  for (const dir of ["x-en", "en-x"] as const) {
    const [text, source, target] = dir === "x-en" ? [it.heard, it.lang, "en"] : [it.ref_en, "en", it.lang];
    const p = speechPrompt(text, target, source, []);
    rows.push({
      key: `${it.lang}|${dir}|${it.id}`, lang: it.lang, dir, id: it.id, source, target,
      gemma_bedrock: gemmaBody(env, "bedrock", p),
      gemma_openrouter: gemmaBody(env, "openrouter", p),
      sol_foundry: { ...foundryPairFields(source, target, "gpt-6-sol-us"), messages: [{ role: "system", content: p.system }, { role: "user", content: p.user }] },
      sol_openrouter: solRequest(env, text, target, source, []),
      terra: openRouterSolBody("openai/gpt-6.1-terra", p),
      flash: { systemInstruction: { parts: [{ text: p.system }] }, contents: [{ role: "user", parts: [{ text: p.user }] }],
        generationConfig: { temperature: 0, thinkingConfig: { thinkingLevel: "low" } } },
      lt_prompt: translateMessages(text, source, target),
    });
  }
}
fs.writeFileSync(`${out}/requests.json`, JSON.stringify(rows));
fs.writeFileSync(`${out}/consts.json`, JSON.stringify({ OPENROUTER_HOSTS, BEDROCK_URL, cleanGemmaSrc: cleanGemma.toString() }));
console.log(rows.length, "requests");
