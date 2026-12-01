// Drives Talk's cutters (LithosSpike/FastPhrases.swift on the app branch feat/talk-room-cutting) over one recorded
// stream (capture.py) as AzureStreamHub and StandardTranslateSession drive them: 100 ms chunks into the hub's
// EnergyTrack (the breath and dip probe) and its quiet gate (3 quiet chunks: hubQuiet), the hub clock after each chunk
// (hubClock / tick), partials with their audio window mapped onto the stream clock (MAI's untimed partials as
// FastPhrases.untimedSpan), finals (forced at Azure's 20 s cut).
//   drive REC.json CLIP.wav ARM OUT.json
// ARM: sentence (every final whole) | boundary (fast-gemma's and mai-gemma's cutter today: 6 s / 8 s) |
//      clause (the plan's "pieces": 2 s / 5 s, 4 words) | room (the plan's "long": 6 s / 8 s with the open-clause
//      guard, and clause for a sentence that starts with under 3 s left for the voice to say) | breath (breath groups,
//      one phrase in flight at a time).
// The voice and the translator are modelled for the two rules that read them: a piece's /v1/speak (translation, then
// its voice streamed back) takes 1.2 s (the app releases breath groups' hold when it returns), and the voice says a
// unit's words at 330 ms a word from then.
// Writes the units with their cut time (stream ms) and each word's end (the end of the first partial that reached
// that many words; the final's end for words only the final has).
import Foundation

@main
struct Drive {
    static let holdMs = 1200.0
    static let msPerWord = 330.0

    static func main() throws {
        let a = CommandLine.arguments
        let rec = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: a[1]))) as! [String: Any]
        let wav = try Data(contentsOf: URL(fileURLWithPath: a[2]))
        let arm = a[3]
        let source = rec["lang"] as! String
        let events = rec["events"] as! [[String: Any]]
        let sentAt = (rec["sentAt"] as! [NSNumber]).map(\.doubleValue)
        let dataAt = wav.range(of: Data("data".utf8))!.lowerBound + 8
        let pcm = wav.subdata(in: dataAt..<wav.count)
        let chunks = pcm.count / 3200
        // Azure's audio clock (only the chunks sent) onto the stream clock.
        func streamMs(_ audioMs: Double) -> Double {
            guard !sentAt.isEmpty else { return audioMs }
            let i = min(max(0, Int(audioMs / 100)), sentAt.count - 1)
            return sentAt[i] + (audioMs - Double(i) * 100)
        }

        var boundary = FastPhrases.BoundaryCutter(source: source, options: arm == "clause" ? .clause : arm == "room" ? .room : .boundary)
        var breath = FastPhrases.BreathCutter(source: source)
        var energy = FastPhrases.EnergyTrack()
        var noiseFloor = 0.0, gateOpen = false, quiet = 0
        var jobs: [[String: Any]] = []
        var marks: [Int: Double] = [:]
        var sentCount = 0
        /// Where the recogniser's last result ended, on its own clock (the audio sent).
        var resultEnd = 0.0
        var voiceEnd = 0.0, busyUntil = 0.0
        var dryStarts = 0, roomStarts = 0
        func emit(_ words: [String], sentence: String?, at: Double, finalEnd: Double?, kind: String) {
            let ends = (0..<words.count).map { i -> Double in marks[sentCount + i + 1] ?? finalEnd ?? at }
            sentCount += words.count
            var j: [String: Any] = ["words": words, "at": at, "ends": ends, "kind": kind]
            if let sentence { j["sentence"] = sentence }
            jobs.append(j)
            if !words.isEmpty { voiceEnd = max(voiceEnd, at + holdMs) + Double(words.count) * msPerWord }
            if arm == "breath", sentence == nil { busyUntil = at + holdMs; breath.busy = true }
        }
        func roomPick(now: Double) {
            guard arm == "room", boundary.isIdle else { return }
            let dry = voiceEnd - now < FastPhrases.CutOptions.dryVoiceS * 1000
            boundary.use(dry ? .clause : .room)
        }
        func idleNow() -> Bool { arm == "breath" ? breath.isIdle : boundary.isIdle }
        var e = 0
        var wasIdle = true
        for k in 0...chunks {
            let chunkEnd = Double(k + 1) * 100
            while e < events.count, (events[e]["at"] as! NSNumber).doubleValue < chunkEnd {
                let ev = events[e]; e += 1
                let at = (ev["at"] as! NSNumber).doubleValue
                let text = ev["text"] as! String
                let off = (ev["offset"] as! NSNumber).doubleValue / 10_000, dur = (ev["duration"] as! NSNumber).doubleValue / 10_000
                // MAI's partials carry no duration (the app reads them as untimed: FastPhrases.untimedSpan); some carry
                // the segment's start as their offset, which isn't where they end.
                let timed = dur > 0
                // Untimed (MAI): as AzureStreamHub's untimedWindow, on the recogniser's own clock (only the audio sent:
                // the gate's silences aren't), from the last result's end to the audio sent so far, less MAI's lag.
                let sent = (ev["sentMs"] as? NSNumber)?.doubleValue ?? 0
                let w: (Double, Double) = timed ? (streamMs(off), streamMs(off + dur))
                    : { let s = FastPhrases.untimedSpan(fromMs: resultEnd, writtenMs: sent); return (streamMs(s.start), streamMs(s.end)) }()
                if ev["partial"] as! Bool {
                    guard !text.isEmpty else { continue }
                    let n = FastPhrases.words(text).count
                    if marks[n] == nil { marks[n] = w.1 }
                    switch arm {
                    case "sentence": break
                    case "breath":
                        let probe = energy
                        breath.dip = { probe.dipMs(from: $0, to: $1) }
                        for p in breath.partial(text, endMs: w.1, nowMs: at) { emit(p, sentence: nil, at: at, finalEnd: nil, kind: "phrase") }
                    default:
                        if wasIdle && boundary.isIdle { roomPick(now: at); if arm == "room" { if boundary.options == .clause { dryStarts += 1 } else { roomStarts += 1 } } }
                        let probe = energy
                        boundary.dip = { probe.dipMs(from: $0, to: $1) }
                        for p in boundary.partial(text, startMs: w.0, endMs: w.1, nowMs: at) { emit(p, sentence: nil, at: at, finalEnd: nil, kind: "piece") }
                    }
                } else {
                    let end = timed ? streamMs(off + dur) : at - 200
                    resultEnd = timed ? off + dur : max(resultEnd, sent - 200)
                    let forced = dur / 1000 >= 20 - 0.5
                    switch arm {
                    case "sentence":
                        emit(FastPhrases.words(text), sentence: text, at: at, finalEnd: end, kind: "whole")
                    case "breath":
                        let r = breath.final(text)
                        breath.busy = false
                        emit(r.words, sentence: text, at: at, finalEnd: end, kind: r.whole ? "whole" : "finish")
                    default:
                        let start = timed ? streamMs(off) : streamMs(resultEnd)
                        if let r = boundary.final(text, startMs: start, endMs: end, forced: forced) {
                            emit(r.words, sentence: r.sentence, at: at, finalEnd: end, kind: r.whole ? "whole" : "finish")
                        }
                    }
                    marks = [:]; sentCount = 0
                }
                wasIdle = idleNow()
            }
            guard k < chunks else { break }
            let chunk = pcm.subdata(in: k * 3200..<(k + 1) * 3200)
            energy.push(pcm: chunk, atMs: Double(k) * 100)
            var s = 0.0
            chunk.withUnsafeBytes { raw in
                for i in 0..<1600 { let v = Double(Int16(littleEndian: raw.loadUnaligned(fromByteOffset: i * 2, as: Int16.self))) / 32768; s += v * v }
            }
            let rms = (s / 1600).squareRoot()
            if !gateOpen { noiseFloor = noiseFloor * 0.95 + rms * 0.05 }
            if rms > max(0.012, noiseFloor * 2.5) { gateOpen = true; quiet = 0 }
            else if gateOpen {
                quiet += 1
                if quiet == 3 {
                    let probe = energy
                    switch arm {
                    case "sentence": break
                    case "breath":
                        breath.dip = { probe.dipMs(from: $0, to: $1) }
                        for p in breath.pause(atMs: chunkEnd) { emit(p, sentence: nil, at: chunkEnd, finalEnd: nil, kind: "phrase") }
                    default:
                        boundary.dip = { probe.dipMs(from: $0, to: $1) }
                        for p in boundary.pause(atMs: chunkEnd) { emit(p, sentence: nil, at: chunkEnd, finalEnd: nil, kind: "piece") }
                    }
                }
                if quiet >= 10 { gateOpen = false; quiet = 0 }
            }
            switch arm {
            case "sentence": break
            case "breath":
                if breath.busy, chunkEnd >= busyUntil { breath.busy = false }
                let probe = energy
                breath.dip = { probe.dipMs(from: $0, to: $1) }
                for p in breath.tick(nowMs: chunkEnd) { emit(p, sentence: nil, at: chunkEnd, finalEnd: nil, kind: "phrase") }
            default:
                if boundary.hasCarried {
                    let ps = boundary.tick(nowMs: chunkEnd)
                    let ended = boundary.endedSentence
                    for (i, p) in ps.enumerated() { emit(p, sentence: i == ps.count - 1 ? ended : nil, at: chunkEnd, finalEnd: nil, kind: "piece") }
                }
            }
        }
        let out: [String: Any] = ["name": rec["name"]!, "lang": source, "arm": arm, "jobs": jobs, "dryStarts": dryStarts, "roomStarts": roomStarts]
        try JSONSerialization.data(withJSONObject: out).write(to: URL(fileURLWithPath: a[4]))
        print("\(rec["name"]!) \(arm): \(jobs.count) units, \(jobs.filter { $0["sentence"] != nil }.count) sentences" + (arm == "room" ? ", dry starts \(dryStarts) of \(dryStarts + roomStarts)" : ""))
    }
}
