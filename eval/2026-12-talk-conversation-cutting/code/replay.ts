// One stream's units (drive's cuts) translated as Talk would: whole sentences by the direction's sentence translator
// (the automatic plan's: Gemma 4 on Bedrock, or gpt-6-sol on Foundry for vi -> en), pieces through the server's real
// phraseTranslate with the app's {soFar, spoken} and 3-sentence context, strictly in order (the app's pipeline):
//   today  (arm "boundary"): mai-gemma's cutter as it runs today, its pieces by the route's own rule (fastphrases.ts
//          boundarySol: sol on Foundry into English);
//   plan arms (clause, room, breath): the plan's piece translator (routes/resolver.ts talkPieceTranslator).
// A unit's text is there at max(its cut, the previous unit's text) + its translator calls' own duration.
//   SERVER_SRC=~/dev/ls-cutting/src tsx replay.ts CUTS.json TARGET OUT.json
import { readFileSync, writeFileSync } from 'node:fs'
import { install, evalEnv, calls, stats } from './shim'

const [cutsPath, to, out] = process.argv.slice(2) as [string, string, string]
const SRC = process.env.SERVER_SRC!
const fp = await import(`${SRC}/fastphrases.ts`)
const gm = await import(`${SRC}/gemma.ts`)
const sl = await import(`${SRC}/sol.ts`)
const rs = await import(`${SRC}/routes/resolver.ts`)
install()
const env = evalEnv()

type Job = { words: string[]; at: number; ends: number[]; sentence?: string; kind: string }
const cuts = JSON.parse(readFileSync(cutsPath, 'utf8')) as { name: string; lang: string; arm: string; jobs: Job[] }
const from = cuts.lang
const sentenceTranslator: string = rs.chooseRoute({ src: from, tgt: to, mode: 'talk', privacy: 'standard' }).translator
const today = cuts.arm === 'boundary'
const route = from === 'en' || from === 'de' ? 'hybrid-gemma' : 'mai-gemma'
const planned = today ? undefined : rs.talkPieceTranslator(from, to, 'standard')
const unspacedTo = ['ja', 'zh', 'yue', 'th', 'km', 'lo', 'my'].includes(to)
const CLOSES = /^[,.;:!?…)\]}»”’、。，]/u
const gap = (t: string) => (unspacedTo ? '' : to === 'fr' && /^[;:!?»]/u.test(t.trimStart()) ? ' ' : CLOSES.test(t.trimStart()) ? '' : ' ')

const callMs = (before: number) => calls.slice(before).filter((c) => c.status === 200).reduce((a, c) => a + (c.t1 - c.t0), 0)
let heard: string[] = []
let spoken = ''
const context: string[] = []
let doneAt = 0
let chain = 0
type Unit = { chain: number; kind: string; source: string; text: string; at: number; textAt: number; callMs: number; ends: number[]; error?: string }
const units: Unit[] = []
const sentences: { chain: number; text: string }[] = []
for (const j of cuts.jobs) {
  const text = j.words.join(' ')
  const before = calls.length
  let said = ''
  let error: string | undefined
  if (j.kind === 'whole') {
    try {
      said = sentenceTranslator === 'sol'
        ? await sl.translateSol(env, j.sentence!, to, from, [...context], undefined, 'standard')
        : await gm.translateGemma(env, j.sentence!, to, from, [...context])
    } catch (e) { error = String(e) }
  } else if (text) {
    heard.push(...j.words)
    const soFar = j.sentence ?? heard.join(' ')
    try { said = await fp.phraseTranslate(env, route, text, to, from, { soFar, spoken, ...(j.sentence !== undefined ? { end: true } : {}) }, [...context], 'standard', planned) } catch (e) { error = String(e) }
    if (said) spoken = spoken ? spoken + gap(said) + said : said
  }
  const ms = callMs(before)
  const textAt = Math.max(j.at, doneAt) + ms
  if (j.kind === 'whole' || text) {
    doneAt = textAt
    units.push({ chain, kind: j.kind, source: j.kind === 'whole' ? j.sentence! : text, text: said, at: j.at, textAt, callMs: ms, ends: j.ends, error })
  }
  if (j.sentence !== undefined) {
    sentences.push({ chain, text: j.sentence })
    heard = []
    spoken = ''
    context.push(j.sentence)
    if (context.length > 3) context.shift()
    chain++
  }
}
const usage = (host: string) => calls.filter((c) => c.host === host).reduce((a, c) => ({ in: a.in + (c.usage?.in ?? 0), out: a.out + (c.usage?.out ?? 0) }), { in: 0, out: 0 })
writeFileSync(out, JSON.stringify({ name: cuts.name, arm: cuts.arm, from, to, sentenceTranslator, pieceTranslator: today ? 'route' : planned, units, sentences, usage: { bedrock: usage('bedrock'), foundry: usage('foundry') }, stats, errors: calls.filter((c) => c.status !== 200).length, calls: calls.length }))
console.log(`${out}: ${units.length} units, ${calls.length} calls (${calls.filter((c) => c.status !== 200).length} not 200), ${units.filter((u) => u.error).length} failed`)
