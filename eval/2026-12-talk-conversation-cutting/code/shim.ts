// A fetch shim for the eval (Bedrock and Foundry only; keys from the environment, never printed).
// A fetch shim for driving the server's real translator code offline:
//   - Bedrock (bedrock-mantle, Gemma 4): the bearer key is replaced by a SigV4 signature with the lithos-evals
//     profile's credentials (AWS_ACCESS_KEY_ID/... in env, exported in a subshell; never printed).
//   - Foundry (sol, Haitian Creole only): the Lithos-foundry eval key from env (FOUNDRY_KEY), with a global
//     concurrency cap and backoff on 429 (counted).
//   - Anything else is refused (no production keys, no fallbacks to other hosts).
// Every call is logged into `calls` with timings, usage and errors.
import { createHash, createHmac } from 'node:crypto'

export type Call = { url: string; t0: number; t1: number; status: number; usage?: { in?: number; out?: number }; error?: string; host: string; body?: unknown; out?: string }
export const calls: Call[] = []
export const stats = { foundry429: 0, bedrock429: 0, refused: 0 }

const realFetch = globalThis.fetch
const sha = (s: string | Buffer) => createHash('sha256').update(s).digest('hex')
const hmac = (k: Buffer | string, s: string) => createHmac('sha256', k).update(s).digest()

function sigv4(url: string, body: string, region: string, service: string): Record<string, string> {
  const u = new URL(url)
  const now = new Date()
  const amz = now.toISOString().replace(/[:-]|\.\d{3}/g, '')
  const day = amz.slice(0, 8)
  const key = process.env.AWS_ACCESS_KEY_ID!, secret = process.env.AWS_SECRET_ACCESS_KEY!, token = process.env.AWS_SESSION_TOKEN
  const headers: Record<string, string> = { 'content-type': 'application/json', host: u.host, 'x-amz-date': amz, 'x-amz-content-sha256': sha(body) }
  if (token) headers['x-amz-security-token'] = token
  const names = Object.keys(headers).sort()
  const canon = ['POST', u.pathname, u.search.slice(1), names.map((n) => `${n}:${headers[n]}\n`).join(''), names.join(';'), sha(body)].join('\n')
  const scope = `${day}/${region}/${service}/aws4_request`
  const sts = ['AWS4-HMAC-SHA256', amz, scope, sha(canon)].join('\n')
  const kDate = hmac('AWS4' + secret, day), kReg = hmac(kDate, region), kSvc = hmac(kReg, service), kSig = hmac(kSvc, 'aws4_request')
  const sig = createHmac('sha256', kSig).update(sts).digest('hex')
  headers.authorization = `AWS4-HMAC-SHA256 Credential=${key}/${scope}, SignedHeaders=${names.join(';')}, Signature=${sig}`
  delete headers.host
  return headers
}

let foundryActive = 0
const foundryWait: (() => void)[] = []
const FOUNDRY_MAX = Number(process.env.FOUNDRY_MAX || 3)
async function foundrySlot(): Promise<() => void> {
  if (foundryActive >= FOUNDRY_MAX) await new Promise<void>((r) => foundryWait.push(r))
  foundryActive++
  return () => { foundryActive--; foundryWait.shift()?.() }
}
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

export function install(): void {
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    const body = typeof init?.body === 'string' ? init.body : ''
    const t0 = Date.now()
    if (url.startsWith('https://bedrock-mantle.')) {
      for (let attempt = 0; ; attempt++) {
        const headers = sigv4(url, body, 'us-east-2', 'bedrock-mantle')
        // This attempt's own start: the lag model uses the successful attempt's duration, not the 429 backoffs.
        const ta = Date.now()
        try {
          const res = await realFetch(url, { method: 'POST', headers, body, signal: init?.signal })
          if (res.status === 429 && attempt < 6) { stats.bedrock429++; await sleep(2000 * (attempt + 1)); continue }
          const text = await res.text()
          let usage: Call['usage']
          let out: string | undefined
          try { const j = JSON.parse(text); usage = { in: j.usage?.prompt_tokens, out: j.usage?.completion_tokens }; out = j.choices?.[0]?.message?.content } catch { /* */ }
          calls.push({ url, t0: ta, t1: Date.now(), status: res.status, usage, host: 'bedrock', body: JSON.parse(body), out, ...(res.ok ? {} : { error: text.slice(0, 200) }) })
          return new Response(text, { status: res.status, headers: { 'content-type': 'application/json' } })
        } catch (e) {
          calls.push({ url, t0, t1: Date.now(), status: 0, host: 'bedrock', error: String(e) })
          throw e
        }
      }
    }
    if (url.includes('/openai/v1/chat/completions') && process.env.FOUNDRY_ENDPOINT && url.startsWith(process.env.FOUNDRY_ENDPOINT)) {
      const release = await foundrySlot()
      try {
        for (let attempt = 0; ; attempt++) {
          const b = JSON.parse(body)
          if (process.env.FOUNDRY_DEPLOYMENT) b.model = process.env.FOUNDRY_DEPLOYMENT
          const res = await realFetch(url, { method: 'POST', headers: { 'api-key': process.env.FOUNDRY_KEY!, 'content-type': 'application/json' }, body: JSON.stringify(b) })
          if (res.status === 429 && attempt < 8) { stats.foundry429++; await sleep(Math.min(30000, 3000 * (attempt + 1))); continue }
          const text = await res.text()
          let usage: Call['usage']
          let out: string | undefined
          try { const j = JSON.parse(text); usage = { in: j.usage?.prompt_tokens, out: j.usage?.completion_tokens }; out = j.choices?.[0]?.message?.content } catch { /* */ }
          calls.push({ url: 'foundry', t0, t1: Date.now(), status: res.status, usage, host: 'foundry', body: b, out, ...(res.ok ? {} : { error: text.slice(0, 200) }) })
          return new Response(text, { status: res.status, headers: { 'content-type': 'application/json' } })
        }
      } finally { release() }
    }
    stats.refused++
    calls.push({ url: url.replace(/\?.*/, ''), t0, t1: t0, status: 0, host: 'refused', error: 'refused by shim' })
    throw new Error('refused by eval shim: ' + url.replace(/\?.*/, ''))
  }) as typeof fetch
}

/** The Env the translator code reads: Bedrock only (a placeholder bearer: the shim signs instead). */
export function evalEnv(): Env {
  return {
    BEDROCK_API_KEY: 'sigv4',
    BOUNDARY_CUTTER: 'true',
    AZURE_AI_ENDPOINT: process.env.FOUNDRY_ENDPOINT,
    AZURE_AI_KEY: 'eval',
    FOUNDRY_DEPLOYMENT: process.env.FOUNDRY_DEPLOYMENT,
  } as unknown as Env
}
