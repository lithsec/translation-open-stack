# English recognisers for Talk: results

## Hearing (449 FLEURS English sentences)

| recogniser | CER | WER | heard exactly | WER − Azure (95% CI) | sentences better / worse than Azure | timing after the audio, median (p90), s | $/audio hour |
|---|---:|---:|---:|---|---|---|---:|
| Azure fast transcription, en-US | 2.37% | 4.99% | 204 | — | — | 0.46 (0.72) request to text | $0.36 |
| MAI-Transcribe-2-Streaming, en-US | 1.72% | 3.8% | 249 | -1.19 (-1.64 to -0.75) | 126 / 37 | last final -0.3 (0.22); stream end 0.16 (0.27) | $0.54 |
| Soniox stt-rt-v6, Talk's start message (no language hint) | 2.72% | 5.77% | 191 | +0.78 (+0.3 to +1.23) | 75 / 119 | last final -0.64 (0.3); stream end 1.55 (1.64) | $0.12 |
| Soniox stt-rt-v6, language hint en | 2.7% | 5.79% | 190 | +0.8 (+0.33 to +1.3) | 74 / 117 | last final -0.63 (0.28); stream end 1.56 (1.65) | $0.12 |

## Translations, answer-key contradictions dropped (headline)

70 directions, 6686 sentences (243 dropped); missing grades 0.

| English given to the translator | adequacy | major-error rate | − Azure: adequacy (95% CI) | − Azure: major (95% CI) | excellent / great / good / fair / basic |
|---|---:|---:|---|---|---|
| clean | 97.8 | 0.49% | +5.87 (+5.49 to +6.27) | -6.43 (-7.06 to -5.83) | 64 / 6 / 0 / 0 / 0 |
| azure | 92.0 | 6.92% | — | — | 0 / 15 / 44 / 11 / 0 |
| mai | 93.6 | 5.20% | +1.61 (+1.32 to +1.93) | -1.72 (-2.24 to -1.20) | 2 / 31 / 35 / 2 / 0 |

- clean against Azure: major-error rate significantly lower in 56 directions (af, ar, be, bg, bn-IN, ca, da, de, el, es, et, fa, fi, fil, fr, gl, gu, ha, hi, hr, hu, hy, id, it, ja, jv, kk, ko, lo, lt, lv, mk, ml, mr, ms, my, nb, ne, nl, pa, pl, pt-BR, ro, ru, sk, sr, sv, sw, ta, th, tr, ur, uz, vi, yue, zh-Hans), higher in 0 (none); adequacy significantly higher in 67, lower in 0. Tier up in 70 (af, am, ar, az, be, bg, bn-IN, ca, cs, da, de, el, es, et, fa, fi, fil, fr, gl, gu, ha, he, hi, hr, hu, hy, id, is, it, ja, jv, ka, kk, km, kn, ko, lo, lt, lv, mk, ml, mn, mr, ms, my, nb, ne, nl, pa, pl, pt-BR, ro, ru, sd, sk, sl, sr, sv, sw, ta, te, th, tr, uk, ur, uz, vi, yue, zh-Hans, zu), down in 0 (none).
- mai against Azure: major-error rate significantly lower in 5 directions (bn-IN, id, ms, ne, sr), higher in 0 (none); adequacy significantly higher in 13, lower in 0. Tier up in 30 (af, ar, bn-IN, ca, da, de, fi, gu, ha, hu, hy, id, kk, lo, lt, mk, ms, my, ne, pt-BR, ru, sd, sr, ta, te, th, tr, uz, yue, zu), down in 2 (is, ml).

| lang | translator | n | azure WER | mai WER | clean adequacy | azure adequacy | mai adequacy | clean major | azure major | mai major | mai − azure major (95% CI) | clean tier | azure tier | mai tier |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| af Afrikaans | Gemma 4 | 96 | 6.04 | 4.16 | 97.1 | 86.5 | 90.9 | 1.0% | 13.5% | 8.3% | -5.2 (-10.4 to +0.0) | excellent | fair | good |
| am Amharic | gpt-6.1-terra | 94 | 4.04 | 2.79 | 96.8 | 92.3 | 93.6 | 0.0% | 3.2% | 2.1% | -1.1 (-3.2 to +0.0) | excellent | great | great |
| ar Arabic | Gemma 4 | 98 | 4.99 | 3.92 | 98.7 | 93.6 | 95.2 | 0.0% | 6.1% | 3.1% | -3.1 (-8.2 to +2.0) | excellent | good | great |
| az Azerbaijani | gpt-6.1-terra | 96 | 4.7 | 3.6 | 97.7 | 92.7 | 94.0 | 0.0% | 3.1% | 4.2% | +1.0 (-2.1 to +5.2) | excellent | great | great |
| be Belarusian | gpt-6.1-terra | 97 | 5.76 | 3.81 | 97.9 | 92.8 | 95.6 | 0.0% | 5.2% | 6.2% | +1.0 (-4.1 to +6.2) | excellent | good | good |
| bg Bulgarian | gpt-6.1-terra | 98 | 4.05 | 3.08 | 98.5 | 94.9 | 94.9 | 1.0% | 5.1% | 5.1% | +0.0 (-3.1 to +3.1) | excellent | good | good |
| bn-IN Bengali (India) | Gemma 4 | 98 | 4.5 | 3.1 | 98.2 | 90.8 | 94.6 | 0.0% | 9.2% | 4.1% | -5.1 (-10.2 to -1.0) | excellent | good | great |
| ca Catalan | gpt-6.1-terra | 98 | 4.69 | 3.67 | 98.2 | 91.3 | 92.3 | 1.0% | 10.2% | 6.1% | -4.1 (-9.2 to +1.0) | excellent | fair | good |
| cs Czech | gpt-6.1-terra | 99 | 4.11 | 3.18 | 98.0 | 96.2 | 96.0 | 1.0% | 2.0% | 2.0% | +0.0 (+0.0 to +0.0) | excellent | great | great |
| da Danish | Gemma 4 | 98 | 4.44 | 3.12 | 96.2 | 90.1 | 92.6 | 1.0% | 8.2% | 4.1% | -4.1 (-9.2 to +1.0) | excellent | good | great |
| de German | Gemma 4 | 100 | 4.43 | 2.95 | 98.2 | 89.0 | 92.5 | 1.0% | 14.0% | 10.0% | -4.0 (-10.0 to +2.0) | excellent | fair | good |
| el Greek | gpt-6.1-terra | 98 | 4.83 | 3.55 | 98.0 | 92.9 | 95.2 | 1.0% | 7.1% | 5.1% | -2.0 (-5.1 to +0.0) | excellent | good | good |
| es Spanish | Gemma 4 | 96 | 4.93 | 3.98 | 99.0 | 91.4 | 92.2 | 0.0% | 7.3% | 8.3% | +1.0 (-2.1 to +5.2) | excellent | good | good |
| et Estonian | gpt-6.1-terra | 99 | 4.64 | 3.31 | 96.7 | 92.9 | 94.2 | 1.0% | 7.1% | 5.1% | -2.0 (-6.1 to +2.0) | excellent | good | good |
| fa Persian | Gemma 4 | 94 | 4.0 | 2.45 | 97.6 | 90.7 | 93.4 | 2.1% | 9.6% | 5.3% | -4.3 (-9.6 to +0.0) | great | good | good |
| fi Finnish | gpt-6.1-terra | 98 | 4.93 | 3.77 | 98.2 | 90.1 | 92.9 | 0.0% | 8.2% | 4.1% | -4.1 (-9.2 to +1.0) | excellent | good | great |
| fil Filipino | Gemma 4 | 94 | 5.64 | 3.93 | 95.7 | 87.2 | 88.0 | 0.0% | 12.8% | 11.7% | -1.1 (-6.4 to +4.3) | excellent | fair | fair |
| fr French | Gemma 4 | 99 | 5.06 | 3.87 | 98.0 | 87.6 | 92.4 | 0.0% | 12.1% | 10.1% | -2.0 (-8.1 to +3.0) | excellent | fair | fair |
| gl Galician | gpt-6.1-terra | 96 | 3.81 | 3.31 | 98.7 | 92.2 | 95.1 | 0.0% | 4.2% | 4.2% | +0.0 (-4.2 to +4.2) | excellent | great | great |
| gu Gujarati | Gemma 4 | 96 | 5.4 | 4.33 | 97.9 | 87.8 | 90.1 | 2.1% | 11.5% | 8.3% | -3.1 (-7.3 to +1.0) | great | fair | good |
| ha Hausa | gpt-6.1-terra | 92 | 4.26 | 3.94 | 94.8 | 92.1 | 92.7 | 1.1% | 5.4% | 3.3% | -2.2 (-5.4 to +0.0) | excellent | good | great |
| he Hebrew | gpt-6.1-terra | 97 | 5.21 | 4.53 | 99.0 | 95.1 | 96.6 | 0.0% | 2.1% | 3.1% | +1.0 (-2.1 to +4.1) | excellent | great | great |
| hi Hindi | Gemma 4 | 95 | 4.23 | 3.13 | 98.9 | 92.9 | 93.2 | 0.0% | 5.3% | 5.3% | +0.0 (-4.2 to +4.2) | excellent | good | good |
| hr Croatian | gpt-6.1-terra | 98 | 4.63 | 3.8 | 98.0 | 94.1 | 95.2 | 0.0% | 6.1% | 5.1% | -1.0 (-6.1 to +4.1) | excellent | good | good |
| hu Hungarian | gpt-6.1-terra | 97 | 4.93 | 4.76 | 98.2 | 95.4 | 95.6 | 1.0% | 5.2% | 3.1% | -2.1 (-6.2 to +2.1) | excellent | good | great |
| hy Armenian | gpt-6.1-terra | 92 | 3.88 | 3.19 | 98.6 | 93.5 | 94.0 | 0.0% | 5.4% | 3.3% | -2.2 (-6.5 to +2.2) | excellent | good | great |
| id Indonesian | Gemma 4 | 96 | 4.41 | 3.74 | 99.0 | 89.3 | 93.0 | 0.0% | 12.5% | 8.3% | -4.2 (-8.3 to -1.0) | excellent | fair | good |
| is Icelandic | gpt-6.1-terra | 42 | 4.45 | 3.45 | 97.0 | 95.2 | 92.3 | 0.0% | 2.4% | 7.1% | +4.8 (+0.0 to +11.9) | excellent | great | good |
| it Italian | Gemma 4 | 96 | 4.74 | 3.76 | 98.2 | 90.6 | 92.2 | 1.0% | 9.4% | 7.3% | -2.1 (-7.3 to +3.1) | excellent | good | good |
| ja Japanese | Gemma 4 | 97 | 4.47 | 3.04 | 98.7 | 92.3 | 93.3 | 0.0% | 6.2% | 7.2% | +1.0 (-2.1 to +5.2) | excellent | good | good |
| jv Javanese | Gemma 4 | 93 | 4.71 | 3.58 | 96.0 | 89.8 | 89.5 | 0.0% | 8.6% | 8.6% | +0.0 (-5.4 to +5.4) | excellent | good | good |
| ka Georgian | gpt-6.1-terra | 97 | 5.04 | 3.74 | 97.4 | 92.3 | 92.3 | 0.0% | 3.1% | 4.1% | +1.0 (-2.1 to +5.2) | excellent | great | great |
| kk Kazakh | gpt-6.1-terra | 99 | 4.08 | 3.48 | 98.5 | 93.9 | 96.7 | 0.0% | 7.1% | 3.0% | -4.0 (-9.1 to +1.0) | excellent | good | great |
| km Khmer | gpt-6.2-sol | 93 | 4.44 | 3.58 | 98.7 | 93.5 | 95.4 | 1.1% | 4.3% | 2.2% | -2.2 (-5.4 to +0.0) | excellent | great | great |
| kn Kannada | gpt-6.1-terra | 93 | 4.43 | 3.31 | 97.3 | 95.2 | 95.2 | 1.1% | 3.2% | 3.2% | +0.0 (+0.0 to +0.0) | excellent | great | great |
| ko Korean | Gemma 4 | 93 | 5.61 | 4.5 | 97.8 | 93.5 | 93.3 | 1.1% | 7.5% | 7.5% | +0.0 (-4.3 to +4.3) | excellent | good | good |
| lo Lao | gpt-6.1-terra | 87 | 4.11 | 3.55 | 97.4 | 93.4 | 94.3 | 0.0% | 5.7% | 4.6% | -1.1 (-3.4 to +0.0) | excellent | good | great |
| lt Lithuanian | gpt-6.1-terra | 97 | 5.04 | 3.75 | 96.6 | 91.2 | 93.8 | 0.0% | 6.2% | 4.1% | -2.1 (-7.2 to +3.1) | excellent | good | great |
| lv Latvian | gpt-6.1-terra | 99 | 4.05 | 3.43 | 97.0 | 90.2 | 94.2 | 2.0% | 9.1% | 5.1% | -4.0 (-9.1 to +0.0) | great | good | good |
| mk Macedonian | gpt-6.1-terra | 99 | 5.07 | 3.97 | 98.7 | 92.7 | 96.2 | 0.0% | 5.1% | 3.0% | -2.0 (-6.1 to +2.0) | excellent | good | great |
| ml Malayalam | gpt-6.1-terra | 97 | 5.44 | 4.11 | 98.7 | 94.3 | 93.6 | 0.0% | 4.1% | 5.2% | +1.0 (-2.1 to +5.2) | excellent | great | good |
| mn Mongolian | gpt-6.1-terra | 94 | 4.74 | 3.16 | 96.8 | 89.4 | 91.5 | 2.1% | 6.4% | 5.3% | -1.1 (-3.2 to +0.0) | great | good | good |
| mr Marathi | Gemma 4 | 96 | 5.15 | 4.07 | 97.7 | 90.9 | 91.9 | 0.0% | 7.3% | 6.2% | -1.0 (-4.2 to +2.1) | excellent | good | good |
| ms Malay | Gemma 4 | 98 | 4.79 | 3.16 | 98.5 | 89.5 | 94.6 | 0.0% | 10.2% | 4.1% | -6.1 (-12.2 to -1.0) | excellent | fair | great |
| my Burmese | Gemma 4 | 95 | 4.45 | 3.32 | 98.2 | 90.8 | 92.9 | 0.0% | 6.3% | 4.2% | -2.1 (-7.4 to +3.2) | excellent | good | great |
| nb Norwegian Bokmål | Gemma 4 | 96 | 4.79 | 3.39 | 98.4 | 91.7 | 92.7 | 0.0% | 6.2% | 6.2% | +0.0 (-3.1 to +3.1) | excellent | good | good |
| ne Nepali | Gemma 4 | 98 | 3.85 | 2.84 | 95.9 | 90.1 | 91.6 | 4.1% | 10.2% | 6.1% | -4.1 (-8.2 to -1.0) | great | fair | good |
| nl Dutch | Gemma 4 | 95 | 4.49 | 2.83 | 97.6 | 90.3 | 91.3 | 0.0% | 8.4% | 6.3% | -2.1 (-7.4 to +3.2) | excellent | good | good |
| pa Punjabi | Gemma 4 | 93 | 4.02 | 3.45 | 97.6 | 89.5 | 91.7 | 0.0% | 9.7% | 7.5% | -2.2 (-8.6 to +3.2) | excellent | good | good |
| pl Polish | Gemma 4 | 98 | 5.09 | 3.76 | 96.9 | 88.8 | 88.5 | 0.0% | 8.2% | 9.2% | +1.0 (-4.1 to +6.1) | excellent | good | good |
| pt-BR Portuguese (Brazil) | Gemma 4 | 95 | 4.33 | 3.27 | 99.7 | 89.5 | 92.9 | 0.0% | 11.6% | 8.4% | -3.2 (-8.4 to +2.1) | excellent | fair | good |
| ro Romanian | gpt-6.1-terra | 98 | 4.07 | 3.0 | 98.7 | 93.9 | 95.7 | 0.0% | 7.1% | 5.1% | -2.0 (-7.1 to +3.1) | excellent | good | good |
| ru Russian | gpt-6.1-terra | 100 | 4.04 | 2.84 | 99.0 | 95.5 | 95.8 | 0.0% | 6.0% | 5.0% | -1.0 (-5.0 to +4.0) | excellent | good | great |
| sd Sindhi | gpt-6.1-terra | 97 | 4.59 | 4.07 | 97.9 | 95.1 | 96.9 | 0.0% | 2.1% | 1.0% | -1.0 (-3.1 to +0.0) | excellent | great | excellent |
| sk Slovak | gpt-6.1-terra | 98 | 5.33 | 4.42 | 97.7 | 91.3 | 91.8 | 1.0% | 8.2% | 6.1% | -2.0 (-7.1 to +3.1) | excellent | good | good |
| sl Slovenian | gpt-6.1-terra | 98 | 4.18 | 3.56 | 96.9 | 94.4 | 95.2 | 1.0% | 3.1% | 3.1% | +0.0 (+0.0 to +0.0) | excellent | great | great |
| sr Serbian | gpt-6.1-terra | 98 | 4.11 | 3.33 | 98.2 | 93.6 | 94.9 | 0.0% | 8.2% | 4.1% | -4.1 (-8.2 to -1.0) | excellent | good | great |
| sv Swedish | gpt-6.1-terra | 97 | 4.01 | 3.75 | 99.0 | 93.3 | 94.6 | 0.0% | 4.1% | 3.1% | -1.0 (-4.1 to +2.1) | excellent | great | great |
| sw Swahili | gpt-6.1-terra | 91 | 4.48 | 3.62 | 96.7 | 93.1 | 92.9 | 0.0% | 6.6% | 5.5% | -1.1 (-5.5 to +3.3) | excellent | good | good |
| ta Tamil | gpt-6.1-terra | 93 | 4.4 | 3.04 | 97.6 | 93.8 | 95.4 | 1.1% | 6.5% | 3.2% | -3.2 (-8.6 to +1.1) | excellent | good | great |
| te Telugu | gpt-6.1-terra | 96 | 3.73 | 2.89 | 99.2 | 94.0 | 96.4 | 0.0% | 3.1% | 1.0% | -2.1 (-6.2 to +2.1) | excellent | great | excellent |
| th Thai | Gemma 4 | 96 | 4.79 | 3.66 | 97.4 | 93.2 | 94.0 | 0.0% | 5.2% | 3.1% | -2.1 (-7.3 to +3.1) | excellent | good | great |
| tr Turkish | Gemma 4 | 98 | 3.29 | 2.84 | 97.7 | 90.8 | 92.3 | 1.0% | 11.2% | 9.2% | -2.0 (-6.1 to +2.0) | excellent | fair | good |
| uk Ukrainian | gpt-6.1-terra | 97 | 4.35 | 3.56 | 98.2 | 94.3 | 96.6 | 0.0% | 2.1% | 2.1% | +0.0 (-3.1 to +3.1) | excellent | great | great |
| ur Urdu | Gemma 4 | 93 | 4.15 | 3.22 | 97.6 | 91.4 | 93.3 | 1.1% | 8.6% | 5.4% | -3.2 (-9.7 to +3.2) | excellent | good | good |
| uz Uzbek | gpt-6.1-terra | 97 | 5.24 | 3.91 | 98.5 | 93.3 | 96.4 | 0.0% | 5.2% | 2.1% | -3.1 (-8.2 to +2.1) | excellent | good | great |
| vi Vietnamese | Gemma 4 | 97 | 4.31 | 3.39 | 98.5 | 91.0 | 89.4 | 0.0% | 7.2% | 9.3% | +2.1 (-2.1 to +6.2) | excellent | good | good |
| yue Cantonese | Gemma 4 | 98 | 4.43 | 3.07 | 97.7 | 90.1 | 92.6 | 0.0% | 5.1% | 3.1% | -2.0 (-7.1 to +3.1) | excellent | good | great |
| zh-Hans Chinese (Simplified) | Gemma 4 | 98 | 4.91 | 3.44 | 96.9 | 91.3 | 92.9 | 0.0% | 8.2% | 6.1% | -2.0 (-7.1 to +4.1) | excellent | good | good |
| zu Zulu | gpt-6.1-terra | 97 | 3.76 | 2.35 | 96.1 | 91.5 | 93.6 | 2.1% | 6.2% | 3.1% | -3.1 (-7.2 to +0.0) | great | good | great |

## Translations, all sentences

70 directions, 6929 sentences; missing grades 0.

| English given to the translator | adequacy | major-error rate | − Azure: adequacy (95% CI) | − Azure: major (95% CI) | excellent / great / good / fair / basic |
|---|---:|---:|---|---|---|
| clean | 97.7 | 0.68% | +5.95 (+5.55 to +6.32) | -6.48 (-7.10 to -5.92) | 69 / 1 / 0 / 0 / 0 |
| azure | 91.7 | 7.16% | — | — | 2 / 19 / 39 / 10 / 0 |
| mai | 93.4 | 5.43% | +1.64 (+1.31 to +1.97) | -1.73 (-2.24 to -1.24) | 6 / 32 / 31 / 1 / 0 |

- clean against Azure: major-error rate significantly lower in 57 directions (af, ar, be, bg, bn-IN, ca, da, de, el, es, et, fa, fi, fil, fr, gl, gu, ha, hi, hr, hu, hy, id, it, ja, jv, kk, ko, lo, lt, lv, mk, ml, mr, ms, my, nb, ne, nl, pa, pl, pt-BR, ro, ru, sk, sr, sv, sw, ta, te, th, tr, ur, uz, vi, yue, zh-Hans), higher in 0 (none); adequacy significantly higher in 68, lower in 0. Tier up in 68 (af, am, ar, az, be, bg, bn-IN, ca, da, de, el, es, et, fa, fi, fil, fr, gl, gu, ha, he, hi, hr, hu, hy, id, is, it, ja, jv, ka, kk, km, kn, ko, lo, lt, lv, mk, ml, mn, mr, ms, my, nb, ne, nl, pa, pl, pt-BR, ro, ru, sk, sl, sr, sv, sw, ta, te, th, tr, uk, ur, uz, vi, yue, zh-Hans, zu), down in 0 (none).
- mai against Azure: major-error rate significantly lower in 5 directions (bn-IN, id, ms, ne, sr), higher in 0 (none); adequacy significantly higher in 13, lower in 0. Tier up in 34 (af, am, ar, bn-IN, ca, da, de, el, et, fa, fi, fr, gu, ha, hu, id, kk, km, lo, lt, lv, mk, ms, my, ne, pt-BR, ro, ru, sr, ta, te, tr, uz, zu), down in 4 (az, be, is, ml).

| lang | translator | n | azure WER | mai WER | clean adequacy | azure adequacy | mai adequacy | clean major | azure major | mai major | mai − azure major (95% CI) | clean tier | azure tier | mai tier |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| af Afrikaans | Gemma 4 | 99 | 6.04 | 4.16 | 97.2 | 86.4 | 90.7 | 1.0% | 14.1% | 9.1% | -5.1 (-10.1 to +0.0) | excellent | fair | good |
| am Amharic | gpt-6.1-terra | 100 | 4.04 | 2.79 | 96.8 | 92.5 | 94.0 | 0.0% | 3.0% | 2.0% | -1.0 (-3.0 to +0.0) | excellent | great | excellent |
| ar Arabic | Gemma 4 | 100 | 4.99 | 3.92 | 98.8 | 93.0 | 95.2 | 0.0% | 7.0% | 3.0% | -4.0 (-10.0 to +1.0) | excellent | good | great |
| az Azerbaijani | gpt-6.1-terra | 100 | 4.7 | 3.6 | 96.2 | 91.8 | 93.0 | 2.0% | 5.0% | 6.0% | +1.0 (-2.0 to +4.0) | excellent | great | good |
| be Belarusian | gpt-6.1-terra | 100 | 5.76 | 3.81 | 98.0 | 93.0 | 95.8 | 0.0% | 5.0% | 6.0% | +1.0 (-4.0 to +6.0) | excellent | great | good |
| bg Bulgarian | gpt-6.1-terra | 100 | 4.05 | 3.08 | 98.2 | 94.8 | 94.2 | 1.0% | 5.0% | 5.0% | +0.0 (-3.0 to +3.0) | excellent | great | great |
| bn-IN Bengali (India) | Gemma 4 | 100 | 4.5 | 3.1 | 98.0 | 90.8 | 94.5 | 0.0% | 9.0% | 4.0% | -5.0 (-10.0 to -1.0) | excellent | good | great |
| ca Catalan | gpt-6.1-terra | 100 | 4.69 | 3.67 | 98.0 | 91.0 | 92.0 | 2.0% | 11.0% | 7.0% | -4.0 (-10.0 to +1.0) | excellent | fair | good |
| cs Czech | gpt-6.1-terra | 100 | 4.11 | 3.18 | 98.0 | 96.2 | 96.0 | 1.0% | 2.0% | 2.0% | +0.0 (+0.0 to +0.0) | excellent | excellent | excellent |
| da Danish | Gemma 4 | 100 | 4.44 | 3.12 | 96.2 | 90.2 | 92.8 | 1.0% | 8.0% | 4.0% | -4.0 (-9.0 to +0.0) | excellent | good | great |
| de German | Gemma 4 | 100 | 4.43 | 2.95 | 98.2 | 89.0 | 92.5 | 1.0% | 14.0% | 10.0% | -4.0 (-10.0 to +2.0) | excellent | fair | good |
| el Greek | gpt-6.1-terra | 100 | 4.83 | 3.55 | 97.8 | 92.5 | 95.0 | 1.0% | 7.0% | 5.0% | -2.0 (-5.0 to +0.0) | excellent | good | great |
| es Spanish | Gemma 4 | 100 | 4.93 | 3.98 | 98.5 | 91.2 | 91.8 | 1.0% | 7.0% | 9.0% | +2.0 (-2.0 to +6.0) | excellent | good | good |
| et Estonian | gpt-6.1-terra | 100 | 4.64 | 3.31 | 96.8 | 93.0 | 94.2 | 1.0% | 7.0% | 5.0% | -2.0 (-6.0 to +2.0) | excellent | good | great |
| fa Persian | Gemma 4 | 100 | 4.0 | 2.45 | 97.5 | 90.8 | 93.2 | 2.0% | 9.0% | 5.0% | -4.0 (-9.0 to +1.0) | excellent | good | great |
| fi Finnish | gpt-6.1-terra | 100 | 4.93 | 3.77 | 97.2 | 89.2 | 92.0 | 1.0% | 9.0% | 5.0% | -4.0 (-9.0 to +0.0) | excellent | good | great |
| fil Filipino | Gemma 4 | 100 | 5.64 | 3.93 | 96.0 | 88.0 | 88.8 | 0.0% | 12.0% | 11.0% | -1.0 (-6.0 to +4.0) | excellent | fair | fair |
| fr French | Gemma 4 | 100 | 5.06 | 3.87 | 97.8 | 87.5 | 92.2 | 0.0% | 12.0% | 10.0% | -2.0 (-8.0 to +3.0) | excellent | fair | good |
| gl Galician | gpt-6.1-terra | 100 | 3.81 | 3.31 | 98.0 | 91.5 | 94.2 | 1.0% | 5.0% | 5.0% | +0.0 (-4.0 to +4.0) | excellent | great | great |
| gu Gujarati | Gemma 4 | 100 | 5.4 | 4.33 | 98.0 | 88.0 | 90.2 | 2.0% | 11.0% | 8.0% | -3.0 (-8.0 to +1.0) | excellent | fair | good |
| ha Hausa | gpt-6.1-terra | 95 | 4.26 | 3.94 | 95.0 | 92.4 | 92.9 | 1.1% | 5.3% | 3.2% | -2.1 (-5.3 to +0.0) | excellent | good | great |
| he Hebrew | gpt-6.1-terra | 100 | 5.21 | 4.53 | 98.5 | 94.5 | 96.2 | 1.0% | 3.0% | 4.0% | +1.0 (-2.0 to +4.0) | excellent | great | great |
| hi Hindi | Gemma 4 | 100 | 4.23 | 3.13 | 98.8 | 91.5 | 92.8 | 0.0% | 7.0% | 6.0% | -1.0 (-5.0 to +3.0) | excellent | good | good |
| hr Croatian | gpt-6.1-terra | 100 | 4.63 | 3.8 | 98.0 | 93.8 | 94.8 | 0.0% | 7.0% | 6.0% | -1.0 (-6.0 to +4.0) | excellent | good | good |
| hu Hungarian | gpt-6.1-terra | 100 | 4.93 | 4.76 | 97.5 | 94.8 | 95.0 | 2.0% | 6.0% | 4.0% | -2.0 (-6.0 to +2.0) | excellent | good | great |
| hy Armenian | gpt-6.1-terra | 100 | 3.88 | 3.19 | 98.2 | 93.2 | 93.8 | 0.0% | 5.0% | 3.0% | -2.0 (-6.0 to +2.0) | excellent | great | great |
| id Indonesian | Gemma 4 | 100 | 4.41 | 3.74 | 99.0 | 89.5 | 93.2 | 0.0% | 12.0% | 8.0% | -4.0 (-8.0 to -1.0) | excellent | fair | good |
| is Icelandic | gpt-6.1-terra | 45 | 4.45 | 3.45 | 97.2 | 94.4 | 92.2 | 0.0% | 4.4% | 8.9% | +4.4 (+0.0 to +11.1) | excellent | great | good |
| it Italian | Gemma 4 | 100 | 4.74 | 3.76 | 98.0 | 90.2 | 91.5 | 1.0% | 10.0% | 8.0% | -2.0 (-7.0 to +3.0) | excellent | good | good |
| ja Japanese | Gemma 4 | 100 | 4.47 | 3.04 | 98.2 | 91.8 | 92.8 | 1.0% | 7.0% | 8.0% | +1.0 (-2.0 to +5.0) | excellent | good | good |
| jv Javanese | Gemma 4 | 100 | 4.71 | 3.58 | 95.8 | 88.5 | 89.2 | 1.0% | 10.0% | 9.0% | -1.0 (-6.0 to +4.0) | excellent | good | good |
| ka Georgian | gpt-6.1-terra | 100 | 5.04 | 3.74 | 97.2 | 92.0 | 91.8 | 0.0% | 3.0% | 4.0% | +1.0 (-2.0 to +5.0) | excellent | great | great |
| kk Kazakh | gpt-6.1-terra | 100 | 4.08 | 3.48 | 98.5 | 94.0 | 96.8 | 0.0% | 7.0% | 3.0% | -4.0 (-9.0 to +1.0) | excellent | good | great |
| km Khmer | gpt-6.2-sol | 100 | 4.44 | 3.58 | 98.8 | 93.8 | 95.8 | 1.0% | 4.0% | 2.0% | -2.0 (-5.0 to +0.0) | excellent | great | excellent |
| kn Kannada | gpt-6.1-terra | 100 | 4.43 | 3.31 | 97.5 | 95.0 | 95.5 | 1.0% | 3.0% | 3.0% | +0.0 (+0.0 to +0.0) | excellent | great | great |
| ko Korean | Gemma 4 | 100 | 5.61 | 4.5 | 98.0 | 93.2 | 93.0 | 1.0% | 8.0% | 8.0% | +0.0 (-4.0 to +4.0) | excellent | good | good |
| lo Lao | gpt-6.1-terra | 99 | 4.11 | 3.55 | 97.7 | 93.9 | 94.9 | 0.0% | 5.1% | 4.0% | -1.0 (-3.0 to +0.0) | excellent | good | great |
| lt Lithuanian | gpt-6.1-terra | 100 | 5.04 | 3.75 | 96.8 | 90.8 | 93.5 | 0.0% | 7.0% | 5.0% | -2.0 (-7.0 to +3.0) | excellent | good | great |
| lv Latvian | gpt-6.1-terra | 100 | 4.05 | 3.43 | 97.0 | 90.2 | 94.2 | 2.0% | 9.0% | 5.0% | -4.0 (-9.0 to +0.0) | excellent | good | great |
| mk Macedonian | gpt-6.1-terra | 100 | 5.07 | 3.97 | 98.5 | 92.0 | 95.8 | 0.0% | 6.0% | 4.0% | -2.0 (-6.0 to +2.0) | excellent | good | great |
| ml Malayalam | gpt-6.1-terra | 100 | 5.44 | 4.11 | 97.8 | 93.2 | 92.5 | 1.0% | 5.0% | 6.0% | +1.0 (-2.0 to +5.0) | excellent | great | good |
| mn Mongolian | gpt-6.1-terra | 100 | 4.74 | 3.16 | 96.8 | 89.8 | 91.5 | 2.0% | 6.0% | 6.0% | +0.0 (-3.0 to +3.0) | excellent | good | good |
| mr Marathi | Gemma 4 | 100 | 5.15 | 4.07 | 97.8 | 90.8 | 91.8 | 0.0% | 8.0% | 6.0% | -2.0 (-6.0 to +2.0) | excellent | good | good |
| ms Malay | Gemma 4 | 100 | 4.79 | 3.16 | 98.5 | 89.8 | 94.8 | 0.0% | 10.0% | 4.0% | -6.0 (-12.0 to -1.0) | excellent | good | great |
| my Burmese | Gemma 4 | 99 | 4.45 | 3.32 | 98.2 | 90.9 | 92.9 | 0.0% | 6.1% | 4.0% | -2.0 (-7.1 to +3.0) | excellent | good | great |
| nb Norwegian Bokmål | Gemma 4 | 100 | 4.79 | 3.39 | 98.2 | 91.5 | 92.5 | 0.0% | 6.0% | 6.0% | +0.0 (-3.0 to +3.0) | excellent | good | good |
| ne Nepali | Gemma 4 | 100 | 3.85 | 2.84 | 95.0 | 89.2 | 90.8 | 5.0% | 11.0% | 7.0% | -4.0 (-9.0 to -1.0) | great | fair | good |
| nl Dutch | Gemma 4 | 100 | 4.49 | 2.83 | 96.8 | 88.8 | 90.5 | 1.0% | 10.0% | 7.0% | -3.0 (-9.0 to +2.0) | excellent | good | good |
| pa Punjabi | Gemma 4 | 100 | 4.02 | 3.45 | 97.8 | 89.2 | 91.5 | 0.0% | 10.0% | 7.0% | -3.0 (-9.0 to +3.0) | excellent | good | good |
| pl Polish | Gemma 4 | 100 | 5.09 | 3.76 | 97.0 | 89.0 | 88.8 | 0.0% | 8.0% | 9.0% | +1.0 (-4.0 to +6.0) | excellent | good | good |
| pt-BR Portuguese (Brazil) | Gemma 4 | 100 | 4.33 | 3.27 | 99.2 | 89.0 | 92.5 | 0.0% | 11.0% | 8.0% | -3.0 (-8.0 to +2.0) | excellent | fair | good |
| ro Romanian | gpt-6.1-terra | 100 | 4.07 | 3.0 | 98.8 | 94.0 | 95.8 | 0.0% | 7.0% | 5.0% | -2.0 (-7.0 to +3.0) | excellent | good | great |
| ru Russian | gpt-6.1-terra | 100 | 4.04 | 2.84 | 99.0 | 95.5 | 95.8 | 0.0% | 6.0% | 5.0% | -1.0 (-5.0 to +4.0) | excellent | good | great |
| sd Sindhi | gpt-6.1-terra | 100 | 4.59 | 4.07 | 98.0 | 95.0 | 97.0 | 0.0% | 2.0% | 1.0% | -1.0 (-3.0 to +0.0) | excellent | excellent | excellent |
| sk Slovak | gpt-6.1-terra | 100 | 5.33 | 4.42 | 97.8 | 91.0 | 91.8 | 1.0% | 9.0% | 7.0% | -2.0 (-7.0 to +3.0) | excellent | good | good |
| sl Slovenian | gpt-6.1-terra | 100 | 4.18 | 3.56 | 97.0 | 94.5 | 95.0 | 1.0% | 3.0% | 3.0% | +0.0 (+0.0 to +0.0) | excellent | great | great |
| sr Serbian | gpt-6.1-terra | 100 | 4.11 | 3.33 | 98.2 | 93.2 | 95.0 | 0.0% | 9.0% | 4.0% | -5.0 (-10.0 to -1.0) | excellent | good | great |
| sv Swedish | gpt-6.1-terra | 100 | 4.01 | 3.75 | 99.0 | 93.0 | 94.2 | 0.0% | 5.0% | 4.0% | -1.0 (-4.0 to +2.0) | excellent | great | great |
| sw Swahili | gpt-6.1-terra | 94 | 4.48 | 3.62 | 96.8 | 93.1 | 93.1 | 0.0% | 6.4% | 5.3% | -1.1 (-5.3 to +3.2) | excellent | good | good |
| ta Tamil | gpt-6.1-terra | 98 | 4.4 | 3.04 | 97.7 | 93.9 | 95.7 | 1.0% | 6.1% | 3.1% | -3.1 (-8.2 to +1.0) | excellent | good | great |
| te Telugu | gpt-6.1-terra | 100 | 3.73 | 2.89 | 99.0 | 93.2 | 95.5 | 0.0% | 4.0% | 2.0% | -2.0 (-6.0 to +2.0) | excellent | great | excellent |
| th Thai | Gemma 4 | 100 | 4.79 | 3.66 | 97.0 | 93.0 | 93.8 | 0.0% | 5.0% | 3.0% | -2.0 (-7.0 to +3.0) | excellent | great | great |
| tr Turkish | Gemma 4 | 100 | 3.29 | 2.84 | 97.5 | 90.5 | 92.0 | 1.0% | 11.0% | 9.0% | -2.0 (-6.0 to +2.0) | excellent | fair | good |
| uk Ukrainian | gpt-6.1-terra | 100 | 4.35 | 3.56 | 98.2 | 94.0 | 96.2 | 0.0% | 3.0% | 3.0% | +0.0 (-3.0 to +3.0) | excellent | great | great |
| ur Urdu | Gemma 4 | 100 | 4.15 | 3.22 | 96.8 | 90.0 | 91.8 | 2.0% | 10.0% | 7.0% | -3.0 (-9.0 to +3.0) | excellent | good | good |
| uz Uzbek | gpt-6.1-terra | 100 | 5.24 | 3.91 | 98.5 | 93.5 | 96.5 | 0.0% | 5.0% | 2.0% | -3.0 (-8.0 to +2.0) | excellent | great | excellent |
| vi Vietnamese | Gemma 4 | 100 | 4.31 | 3.39 | 98.2 | 91.0 | 89.5 | 0.0% | 7.0% | 9.0% | +2.0 (-2.0 to +6.0) | excellent | good | good |
| yue Cantonese | Gemma 4 | 100 | 4.43 | 3.07 | 97.8 | 90.0 | 92.5 | 0.0% | 5.0% | 3.0% | -2.0 (-7.0 to +3.0) | excellent | great | great |
| zh-Hans Chinese (Simplified) | Gemma 4 | 100 | 4.91 | 3.44 | 96.8 | 91.2 | 92.5 | 0.0% | 8.0% | 6.0% | -2.0 (-8.0 to +3.0) | excellent | good | good |
| zu Zulu | gpt-6.1-terra | 100 | 3.76 | 2.35 | 96.2 | 91.8 | 93.8 | 2.0% | 6.0% | 3.0% | -3.0 (-7.0 to +0.0) | excellent | good | great |
