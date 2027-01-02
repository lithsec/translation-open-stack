# nemotron-stt: English words as they are spoken (a trial)

A small service beside the stack that hears English with
[Nemotron Speech Streaming English 0.6B](https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b), for
simultaneous rooms of the `alignatt` policy whose speaker's language is set to English. It is the first pass only:
Whisper still hears each whole turn at its end, and the translation is finished from that
([`server/first_pass.py`](../../server/first_pass.py)).

It is off unless you start the stack with `NEMOTRON=1`:

```bash
NEMOTRON=1 bash scripts/prepare-live-stt.sh                      # once: the model (2.5 GB), checked against models.lock
NEMOTRON=1 LITHOS_STREAM_POLICY=alignatt GEMMA_QUANT=fp8 bash scripts/run.sh
```

It runs in krama's virtualenv, which has the transformers it needs. Settings: `NEMOTRON_DELAY_MS` (160, or 560),
`NEMOTRON_STREAMS` (8 rooms), `NEMOTRON_PORT` (8796), `NEMOTRON_DIR`, `NEMOTRON_LOG`.

## How it works

- `hearing.py`: the model hears audio in chunks of 160 ms, keeps its state from chunk to chunk and never takes a word
  back. Turns follow one another in one stream, without the silence between them. Only after a cut without a pause does
  the stream start afresh, because the next turn then begins with audio it has heard.
- `server.py`: the socket. One connection per room, and one thread for the model: rooms wait for each other there. Its
  header describes the messages. `/health` says that it is up; `/info` gives step times and waits.

When the service cannot be reached, is full, falls more than 2 s behind or gives no words in 4 s of speech, the room's
Whisper passes take over inside the same turn. Nothing said is lost, because the room has kept the turn's audio. The
service is tried again at the start of a turn, 30 s later (`LIVE_STT_RETRY_S`).

## What has been measured

On a Mac, in the audio's own time, not the machine's. English, turns as a room cuts them.

| | words | wrong in 1,000 | missed in 1,000 | word error rate | a word is there after: half, nine in ten |
|---|---|---|---|---|---|
| Talks, this service | 7,223 | 30 | 15 | 4.5% | 0.3 s, 0.6 s |
| Talks, Whisper's words that two passes agree on | | 25 | 13 | 3.8% | 1.5 s, 2.4 s |
| A conversation, this service | 590 | 34 | 93 | 12.4% | 0.1 s, 0.4 s |
| A conversation, Whisper | | 70 | 92 | 15.6% | 1.8 s, 3.7 s |
| A very fast speaker, this service | 877 | 50 | 88 | 13.3% | 0.3 s, 0.9 s |
| A very fast speaker, Whisper | | 215 | 56 | 29.4% | 1.7 s, 4.5 s |

The room waits up to 0.3 s more for the newest word, which may still get letters or a full stop. In four minutes
without speech this service wrote nothing. It finds 28% of the full stops in the talks (Whisper 94%); the end of the
turn stands in for most of the others.

`NEMOTRON_STOPS_S=2.7` (0, the default: off) has Whisper hear the open turn every so many seconds and puts its full
stops, never its words, on this service's words, where both heard the words around them alike. On the talks that would
add 37: 25 where the speaker's text has a sentence end, 2 at a semicolon, colon or dash, 8 at a comma and 2 at no mark.
It is there to find out by ear whether the sooner voice is worth them.

With a stream begun afresh at every turn the word error rate of the talks was
5.6%. The times leave out the GPU's own time for a step.

It was not yet run on a GPU: how many rooms one card hears at once is not known.

## Licence

The [NVIDIA Open Model License](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-open-model-license/):
commercial use is allowed. The stack downloads the model from Hugging Face and does not pass it on. Whoever does must
give the licence with it and the notice "Licensed by NVIDIA Corporation under the NVIDIA Open Model License".
