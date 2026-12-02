// The translator Talk answers with first today, for every direction of PR #113 (70 languages) and PR #110 (seven more),
// from lithos-server main (read only): autoPlan (src/routes/plan.ts) at Standard, mode "talk", every test route
// runnable, Soniox off and on; where the plan ends on sol, the front translator in front of it (src/terra.ts frontFor:
// terra or gpt-6.2-sol). Same method as eval/2026-12-talk-translators-english-heard/code/routing_now.ts.
//   echo 'export const env = {}; export class DurableObject {}; export class WorkerEntrypoint {}' > /tmp/stub.ts
//   esbuild routing_now.ts --bundle --platform=node --format=cjs --alias:cloudflare:workers=/tmp/stub.ts --outfile=OUT/r.cjs
//   node OUT/r.cjs PICKS_113 PICKS_110 OUT.json   (PICKS: ../2026-12-talk-translators-100/items.json, ../2026-12-talk-translators-extra/items.json)
import fs from "node:fs";
import { autoPlan } from "../../../../lithos-server/src/routes/plan";
import { TEST_ROUTES } from "../../../../lithos-server/src/testroutes";
import { frontFor } from "../../../../lithos-server/src/terra";

const out: Record<string, unknown> = {};
for (const [set, file] of [["113", process.argv[2]!], ["110", process.argv[3]!]] as const) {
  for (const lang of Object.keys(JSON.parse(fs.readFileSync(file, "utf8")))) {
    for (const [dir, src, tgt] of [["x-en", lang, "en"], ["en-x", "en", lang]] as const) {
      const row: Record<string, unknown> = { set, front: frontFor(src, tgt) };
      for (const soniox of [false, true]) {
        const d = autoPlan({ source: src, target: tgt, mode: "talk", privacy: "standard", routes: TEST_ROUTES, soniox }).direction;
        const first = d.translator === "sol" && frontFor(src, tgt) ? frontFor(src, tgt) : d.translator;
        row[soniox ? "sonioxOn" : "sonioxOff"] = { route: d.route, translator: d.translator, first, reason: d.reason.slice(0, 200) };
      }
      out[`${lang}|${dir}`] = row;
    }
  }
}
fs.writeFileSync(process.argv[4]!, JSON.stringify(out, null, 1));
