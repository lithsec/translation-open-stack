// sol (Foundry gpt-6-sol-us, reasoning low) translates each piece in order, as the server's /v1/speak does for a piece
// Omnilingual heard: speechPrompt with `before` (piececontext.ts: the speaker's last 2 pieces, each's last 600 chars,
// and the newest one's translation), plus the app's 3 earlier sentences as context (replaced by `before` when present).
// (From PR #161's replay, unchanged but for Haitian Creole.) Each unit (units.py) is translated in order per clip.
//   esbuild translate.ts --bundle --platform=node --format=esm --outfile=translate.mjs
//   node translate.mjs OUT.json units/<lang>_<v>.json ...   (FOUNDRY_ENDPOINT, FOUNDRY_KEY in env)
import { speechPrompt } from "/Users/sstone/dev/ls-cutter/src/standard";
import { tail } from "./tail";
import fs from "node:fs";
const URL_ = process.env.FOUNDRY_ENDPOINT!, KEY = process.env.FOUNDRY_KEY!, DEP = "gpt-6-sol-us";
const NAMES: Record<string, string> = { km: "km", lo: "lo", ht: "ht" };

async function sol(system: string, user: string): Promise<string> {
  for (let a = 0; a < 5; a++) {
    try {
      const r = await fetch(`${URL_}/openai/v1/chat/completions`, {
        method: "POST", headers: { "api-key": KEY, "content-type": "application/json" },
        body: JSON.stringify({ model: DEP, reasoning_effort: "low", messages: [{ role: "system", content: system }, { role: "user", content: user }] }),
      });
      if (r.status === 429 || r.status >= 500) { await new Promise((s) => setTimeout(s, 4000 * (a + 1))); continue; }
      const j: any = await r.json();
      if (!r.ok) return `[[error ${r.status} ${JSON.stringify(j).slice(0, 120)}]]`;
      return (j.choices?.[0]?.message?.content ?? "").trim();
    } catch { await new Promise((s) => setTimeout(s, 4000 * (a + 1))); }
  }
  return "[[failed]]";
}

async function clip(src: string, pieces: any[]) {
  let before: string[] = [], translation = ""; const ctx: string[] = [];
  for (const p of pieces) {
    const text = (p.hyp ?? "").trim();
    if (!text) { p.out = ""; continue; }
    const prompt = speechPrompt(text, "en", src, ctx.slice(-3), before.length ? { before: [...before], ...(translation ? { translation } : {}) } : undefined);
    const t0 = Date.now(); p.out = await sol(prompt.system, prompt.user); p.solMs = Date.now() - t0;
    before.push(tail(text, 600)); if (before.length > 2) before.shift();
    translation = p.out.startsWith("[[") ? "" : tail(p.out, 600);
    ctx.push(text);
  }
}

const [out, ...files] = process.argv.slice(2);
const res: any = fs.existsSync(out) ? JSON.parse(fs.readFileSync(out, "utf8")) : {};
for (const f of files) {
  const name = f.split("/").pop()!.replace(".json", ""); if (res[name]) continue;
  const d = JSON.parse(fs.readFileSync(f, "utf8")); const src = NAMES[name.split("_")[0]];
  const queue = [...d.clips]; // two clips at a time: at most 2 requests in flight (evals share production's limit)
  await Promise.all([0, 1].map(async () => { for (let c; (c = queue.shift()); ) await clip(src, c.pieces); }));
  res[name] = d; fs.writeFileSync(out, JSON.stringify(res));
  const ps = d.clips.flatMap((c: any) => c.pieces);
  console.log(name, ps.length, "pieces", ps.filter((p: any) => String(p.out).startsWith("[[")).length, "errors");
}
