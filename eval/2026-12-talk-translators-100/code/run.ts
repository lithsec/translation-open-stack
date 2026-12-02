// #108's run.ts (../../2026-12-talk-translators/code/run.ts) with two more translators called exactly as terra is
// (Live Translation's openRouterSolBody: streamed, reasoning low, zdr, data_collection deny, only azure/us, no fallbacks;
// Talk's prompt): sol62 = openai/gpt-6.2-sol, luna = openai/gpt-6-luna; and KEYS_FILE (a JSON list of request keys:
// only those run), for the stages. Resumable: a key already answered by a translator is skipped.
//   esbuild run.ts --bundle --platform=node --format=cjs --outfile=OUT/run.cjs
//   OPENROUTER_KEY=… GEMINI_KEY=… FOUNDRY_KEY=… node OUT/run.cjs DATA_DIR TRANSLATOR SHARD/SHARDS [limit]
// One translator and one call in flight per process: in one Node process a request waits behind another open request
// to the same origin (~/dev/audits/2026-11-23 bench, section 6), which would inflate the latencies. "At most 3 in flight
// per provider" is 3 processes (shards 0/3, 1/3, 2/3) per translator.
// AWS credentials for Bedrock come from the lithos-evals profile (aws configure export-credentials), never printed.
//
// Hosts, in Talk's Standard order (lithos-server src/gemma.ts, src/sol.ts):
//   gemma: Bedrock bedrock-mantle us-east-2 (google.gemma-4-31b), then OpenRouter with the zero-retention host list.
//          Production authenticates to Bedrock with an API key (BEDROCK_API_KEY); here SigV4 with the eval IAM user
//          (Live Translation's signBedrock), the same endpoint, model and body. Not streamed (as Talk).
//   sol:   Foundry gpt-6-sol-us (foundryPairFields: reasoning_effort low, prompt_cache_key), then OpenRouter
//          openai/gpt-6-sol pinned to azure/us. Not streamed (as Talk).
//   terra: OpenRouter openai/gpt-6.1-terra with Live Translation's openRouterSolBody (stream, reasoning low, zdr,
//          data_collection deny, only azure/us, no fallbacks). Streamed (as LT).
//   flash: Gemini API gemini-3.8-flash, streamGenerateContent, geminiOnce's body (temperature 0, thinkingLevel low).
//          Streamed (as LT's geminiOnce).
// Eval-only differences: a 30 s timeout per attempt (production: Gemma 8 s, Foundry first 8 s, OpenRouter sol 6 s,
// Gemini 6 s), so slow answers are measured, not lost (records keep whether production's timeout was passed); 429/
// 503/529 retried on the same host with backoff (production moves to the next host or a fallback); OpenRouter
// bodies ask for usage accounting (`usage: {include: true}`, which Talk's bodies carry too) to record the cost.
import fs from "node:fs";
import { execFileSync } from "node:child_process";
import { signBedrock } from "../../../../live-translation/src/main/providers/bedrock-auth";
import { cleanGemma, BEDROCK_URL, OPENROUTER_URL } from "../../../../lithos-server/src/gemma";

const DATA = process.argv[2]!;
const ONLY = [process.argv[3]!];
const [SHARD, SHARDS] = (process.argv[4] ?? "0/1").split("/").map(Number) as [number, number];
const LIMIT = Number(process.argv[5] ?? "0") || Infinity;
const FOUNDRY_URL = "https://lithos-foundry.cognitiveservices.azure.com/openai/v1/chat/completions";
const FLASH = "gemini-3.8-flash";
const GEMINI_URL = `https://generativelanguage.googleapis.com/v1beta/models/${FLASH}:streamGenerateContent?alt=sse`;
const BENCH_TIMEOUT_MS = 30_000;
const PROD_TIMEOUT_MS: Record<string, number> = { "gemma-bedrock": 8_000, "gemma-openrouter": 8_000, "sol-foundry": 8_000, "sol-openrouter": 6_000, terra: 6_000, flash: 6_000, sol62: 6_000, luna: 6_000 };
const NEW_MODELS: Record<string, string> = { sol62: "openai/gpt-6.2-sol", luna: "openai/gpt-6-luna" };
// $ per 1M tokens (lithos-server src/prices.ts; Flash: Gemini API standard tier, the 2026-11-23 bench).
const PRICE: Record<string, [number, number]> = { "gemma-bedrock": [0.14, 0.4], "sol-foundry": [2.2, 11], flash: [0.75, 3.75] };
const STOP_SHARD_USD = Number(process.env.STOP_SHARD_USD ?? "8");

const c = JSON.parse(execFileSync("aws", ["--profile", "lithos-evals", "configure", "export-credentials", "--format", "process"], { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] }));
const aws = { accessKeyId: c.AccessKeyId, secretAccessKey: c.SecretAccessKey, sessionToken: c.SessionToken };
const OR = process.env.OPENROUTER_KEY ?? "", GK = process.env.GEMINI_KEY ?? "", FK = process.env.FOUNDRY_KEY ?? "";
if (!OR) throw Error("the OpenRouter key is missing from the environment");

type Req = Record<string, any> & { key: string };
type Rec = { translator: string; key: string; lang: string; dir: string; id: number; host?: string; text: string; firstMs?: number; totalMs?: number;
  overProdTimeout?: boolean; tokensIn?: number; tokensOut?: number; reasoning?: number; costUsd?: number; costSource?: string; tries: number; errors: string[] };

const OUT = `${DATA}/calls/${ONLY[0]}-${SHARD}.jsonl`;
fs.mkdirSync(`${DATA}/calls`, { recursive: true });
const done = new Set<string>();
let spent = 0;
if (fs.existsSync(OUT)) for (const l of fs.readFileSync(OUT, "utf8").split("\n").filter(Boolean)) {
  const r = JSON.parse(l) as Rec;
  spent += r.costUsd ?? 0;
  if (r.text) done.add(`${r.translator}|${r.key}`);
}
const KEYS = process.env.KEYS_FILE ? new Set<string>(JSON.parse(fs.readFileSync(process.env.KEYS_FILE, "utf8"))) : null;
const reqs: Req[] = (JSON.parse(fs.readFileSync(`${DATA}/requests.json`, "utf8")) as Req[]).filter((r) => !KEYS || KEYS.has(r.key)).filter((_, i) => i % SHARDS === SHARD);
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const BUSY = new Set([429, 503, 529, 500, 502, 504]);

type Attempt = { ok: boolean; busy?: boolean; status?: number; text: string; firstMs?: number; totalMs: number; usage?: any; err?: string };

async function plain(url: string, headers: Record<string, string>, body: unknown, sign?: boolean): Promise<Attempt> {
  const s = JSON.stringify(body);
  const t0 = performance.now();
  try {
    const res = await fetch(url, { method: "POST", headers: sign ? signBedrock(aws, url, s) : headers, body: s, signal: AbortSignal.timeout(BENCH_TIMEOUT_MS) });
    const totalMs = performance.now() - t0;
    if (!res.ok) return { ok: false, busy: BUSY.has(res.status), status: res.status, text: "", totalMs, err: `${res.status} ${(await res.text()).slice(0, 160)}` };
    const j: any = await res.json();
    const text = (j.choices?.[0]?.message?.content ?? "").trim();
    return { ok: !!text, status: res.status, text, firstMs: totalMs, totalMs: performance.now() - t0, usage: { ...j.usage, provider: j.provider, finish: j.choices?.[0]?.finish_reason }, err: text ? undefined : `blank ${j.choices?.[0]?.finish_reason ?? ""}` };
  } catch (e) {
    return { ok: false, text: "", totalMs: performance.now() - t0, err: String((e as Error).name === "TimeoutError" ? "timeout" : e) };
  }
}

/** One streamed request (OpenRouter's or Gemini's SSE). */
async function streamed(url: string, headers: Record<string, string>, body: unknown, gemini: boolean): Promise<Attempt> {
  const t0 = performance.now();
  let text = "", firstMs: number | undefined, usage: any;
  try {
    const res = await fetch(url, { method: "POST", headers, body: JSON.stringify(body), signal: AbortSignal.timeout(BENCH_TIMEOUT_MS) });
    if (!res.ok || !res.body) return { ok: false, busy: BUSY.has(res.status), status: res.status, text: "", totalMs: performance.now() - t0, err: `${res.status} ${(await res.text()).slice(0, 160)}` };
    const dec = new TextDecoder();
    let buf = "";
    for await (const chunk of res.body as any) {
      buf += dec.decode(chunk, { stream: true });
      let i: number;
      while ((i = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, i).trim();
        buf = buf.slice(i + 1);
        if (!line.startsWith("data:")) continue;
        const d = line.slice(5).trim();
        if (!d || d === "[DONE]") continue;
        let j: any;
        try { j = JSON.parse(d); } catch { continue; }
        let piece = "";
        if (gemini) {
          piece = (j.candidates?.[0]?.content?.parts ?? []).filter((p: any) => !p.thought).map((p: any) => p.text ?? "").join("");
          if (j.usageMetadata) usage = { ...j.usageMetadata, modelVersion: j.modelVersion, finish: j.candidates?.[0]?.finishReason ?? usage?.finish };
        } else {
          if (j.error) return { ok: false, busy: BUSY.has(Number(j.error.code)), status: Number(j.error.code) || 0, text, totalMs: performance.now() - t0, err: `stream error ${JSON.stringify(j.error).slice(0, 160)}` };
          piece = j.choices?.[0]?.delta?.content ?? "";
          if (j.usage) usage = { ...j.usage, provider: j.provider };
        }
        if (!text) piece = piece.replace(/^\s+/, "");
        if (piece) { firstMs ??= performance.now() - t0; text += piece; }
      }
    }
    text = text.trim();
    return { ok: !!text, status: res.status, text, firstMs, totalMs: performance.now() - t0, usage, err: text ? undefined : "blank" };
  } catch (e) {
    return { ok: false, text: text.trim(), firstMs, totalMs: performance.now() - t0, err: String((e as Error).name === "TimeoutError" ? "timeout" : e) };
  }
}

/** One host with 429/5xx backoff: up to 5 tries. */
async function withBackoff(rec: Rec, host: string, call: () => Promise<Attempt>): Promise<Attempt> {
  let a!: Attempt;
  for (let i = 0; i < 5; i++) {
    rec.tries++;
    a = await call();
    if (a.ok || !a.busy) return a;
    rec.errors.push(`${host}: ${a.err}`);
    await sleep(2000 * 2 ** i + Math.random() * 1000);
  }
  return a;
}

const orHeaders = { authorization: `Bearer ${OR}`, "content-type": "application/json", "x-title": "Lithos Talk eval" };

async function translate(t: string, r: Req): Promise<Rec> {
  const rec: Rec = { translator: t, key: r.key, lang: r.lang, dir: r.dir, id: r.id, text: "", tries: 0, errors: [] };
  const hosts: [string, () => Promise<Attempt>][] =
    t === "gemma" ? [["gemma-bedrock", () => plain(BEDROCK_URL, {}, r.gemma_bedrock, true)], ["gemma-openrouter", () => plain(OPENROUTER_URL, orHeaders, r.gemma_openrouter)]]
    : t === "sol" ? [["sol-foundry", () => plain(FOUNDRY_URL, { "api-key": FK, "content-type": "application/json" }, r.sol_foundry)], ["sol-openrouter", () => plain(OPENROUTER_URL, orHeaders, r.sol_openrouter)]]
    : t === "terra" ? [["terra", () => streamed(OPENROUTER_URL, orHeaders, { ...r.terra, usage: { include: true } }, false)]]
    : NEW_MODELS[t] ? [[t, () => streamed(OPENROUTER_URL, orHeaders, { ...r.terra, model: NEW_MODELS[t], usage: { include: true } }, false)]]
    : [["flash", () => streamed(GEMINI_URL, { "x-goog-api-key": GK, "content-type": "application/json" }, r.flash, true)]];
  for (const [host, call] of hosts) {
    const a = await withBackoff(rec, host, call);
    const u = a.usage ?? {};
    const tin = u.prompt_tokens ?? u.promptTokenCount, tout = u.completion_tokens ?? ((u.candidatesTokenCount ?? 0) + (u.thoughtsTokenCount ?? 0) || undefined);
    const reasoning = u.completion_tokens_details?.reasoning_tokens ?? u.thoughtsTokenCount;
    let cost = typeof u.cost === "number" ? u.cost : undefined, src = cost !== undefined ? "provider" : undefined;
    if (cost === undefined && tin !== undefined && PRICE[host]) { cost = (tin * PRICE[host][0] + (tout ?? 0) * PRICE[host][1]) / 1e6; src = "list"; }
    if (cost) { rec.costUsd = (rec.costUsd ?? 0) + cost; rec.costSource = src; spent += cost; }
    if (a.ok) {
      Object.assign(rec, { host, text: t === "gemma" ? cleanGemma(a.text) : a.text, firstMs: Math.round(a.firstMs ?? a.totalMs), totalMs: Math.round(a.totalMs),
        overProdTimeout: a.totalMs > PROD_TIMEOUT_MS[host]!, tokensIn: tin, tokensOut: tout, reasoning, provider: u.provider, modelVersion: u.modelVersion });
      return rec;
    }
    rec.errors.push(`${host}: ${a.err}`);
  }
  return rec;
}

// sol's Foundry deployment shares 100 requests a minute with production: 45/min in all, 15/min per shard of 3.
const solStarts: number[] = [];
async function solGate() {
  for (;;) {
    const now = Date.now();
    while (solStarts.length && now - solStarts[0]! > 60_000) solStarts.shift();
    if (solStarts.length < Math.floor(45 / SHARDS)) { solStarts.push(now); return; }
    await sleep(60_000 - (now - solStarts[0]!) + 50);
  }
}

const out = fs.openSync(OUT, "a");
async function lane(t: string) {
  const todo = reqs.filter((r) => !done.has(`${t}|${r.key}`)).slice(0, LIMIT);
  let n = 0, errs = 0;
  const worker = async () => {
    for (;;) {
      if (spent > STOP_SHARD_USD) { console.log(`STOP: this shard spent $${spent.toFixed(2)}`); return; }
      const r = todo.shift();
      if (!r) return;
      if (t === "sol") await solGate();
      const rec = await translate(t, r);
      fs.writeSync(out, JSON.stringify(rec) + "\n");
      n++;
      if (!rec.text) errs++;
      if (n % 100 === 0) console.log(`${t}: ${n} done, ${errs} failed, ${todo.length} left, spent ~$${spent.toFixed(2)}`);
    }
  };
  await worker();
  console.log(`${t}: finished ${n}, ${errs} failed`);
}
void (async () => {
  console.log(`spent so far ~$${spent.toFixed(2)}`);
  await Promise.all(ONLY.map(lane));
  console.log(`total spent ~$${spent.toFixed(2)}`);
})();
