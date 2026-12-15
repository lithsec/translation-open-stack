# fatiman-tts: Fatiman-TTS-v2, a Haitian Creole voice (TEST)

Fatiman-TTS-v2 speaks Haitian Creole over omni-stt's `/speak` protocol. It runs as the engine `fatiman` on the shared
low-resource GPU (`services/lowres-gpu`); it is not part of the stack. Only the model's stock voices are served:
`female6` for a woman, `man2` for a man. Any other voice name is refused, and no voice is cloned.

- `TTS_ENGINE=batch` (the default on CUDA): `fatiman_batch.BatchEngine`, which runs up to `TTS_SLOTS` (16) sentences
  in one batch, each step replayed as a CUDA graph (`TTS_CUDA_GRAPH`, on by default on CUDA). `TTS_ENGINE=lock`
  (the default on CPU) says one sentence at a time.
- `TTS_MAX_CONNECTIONS` (default `TTS_SLOTS`): past this many sockets, a new socket is closed with 4429. On the shared
  GPU, `deploy.sh` sets both from `FATIMAN_STREAMS` (12).
- Auth is krama-stt's: the Omnilingual token or a signed stack token (`stack_auth.py`).
- Digits are spelled as Kreyòl words (omni-stt's `ht_numbers.py`), as the model card asks.

The protocol: connect to `wss://host/speak?voice=female6`, then:

    hello    {"type":"hello","lang":"ht","voices":["female6","man2"],"voice":"female6","rate":24000}
    speak    {"type":"speak","text":"...","voice":"man2","id":"7"}
    answer   {"type":"sentence","id":"7"}, PCM16 at 24 kHz as binary frames, then {"type":"done","id":"7"}
             or {"type":"error","id":"7","detail":"..."}

`GET /health` answers 200 once the model is loaded. `GET /info` gives the settings, the counters and the credit.

## Licence

The service code is this repository's licence.

The model is **Fatiman-TTS-v2** by jsbeaudry (`jsbeaudry/Fatiman-TTS-v2`, revision
`e61a0a645cd616dc52fb70ff684640a1cb506bd0`), licensed **CC-BY-4.0**
(https://creativecommons.org/licenses/by/4.0/). It is a fine-tune of **Pocket TTS** by Kyutai (`kyutai/pocket-tts`),
also CC-BY-4.0. The `pocket-tts` library is MIT. The image carries the credit in `/opt/fatiman/LICENSE.model.txt`,
and `/info` returns it.
