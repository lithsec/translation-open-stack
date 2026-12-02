# Pareto fronts of the free search (unseen clips)

Each language: 4,000 Optuna TPE trials on the tuning clips (even-numbered), objectives lag p90 (sentence end -> its piece closed) and mid-sentence cuts per sentence; every distinct front point re-scored on the unseen clips (odd-numbered). Times in seconds; a turn's length counts from the chunk that opened it.


## Khmer

| Trial | Rule | Tuning p90 | Unseen p50 / p90 | Unseen mid-sentence cuts per sentence | Unseen pieces / min |
|---|---|---:|---|---:|---:|
| A (today) | 0.9 s; 0.5 s from 8.0 s; under 2.5 s waits 1.5 s; cap 15.0 s | 9.32 | 1.86 / 12.14 | 0.77 | 5.6 |
| 993 | 0.4 s; under 0.2 s waits 1.2 s; cap 5.0 s | 2.64 | 0.42 / 4.55 | 3.0 | 17.3 |
| 3693 | 0.4 s; under 0.2 s waits 1.2 s; cap 5.2 s | 3.14 | 0.42 / 4.74 | 2.93 | 17.0 |
| 202 | 0.4 s; under 0.2 s waits 1.2 s; cap 5.6 s | 3.41 | 0.42 / 5.04 | 2.84 | 16.6 |
| 916 | 0.4 s; under 0.2 s waits 1.2 s; cap 8.8 s | 3.65 | 0.44 / 7.61 | 2.41 | 14.3 |
| 2495 | 0.4 s; under 0.2 s waits 1.2 s; cap 9.0 s | 3.85 | 0.44 / 7.49 | 2.41 | 14.3 |
| 2489 | 0.4 s; under 0.2 s waits 1.2 s; cap 9.2 s | 4.05 | 0.44 / 7.61 | 2.39 | 14.2 |
| 434 | 0.9 s; under 0.2 s waits 1.2 s; cap 5.2 s | 4.29 | 1.67 / 4.65 | 2.16 | 12.1 |
| 612 | 0.9 s; under 0.8 s waits 1.7 s; cap 5.2 s | 4.32 | 1.74 / 4.65 | 2.09 | 11.7 |
| 172 | 0.9 s; under 1.4 s waits 1.5 s; cap 5.2 s | 4.33 | 1.7 / 4.65 | 2.09 | 11.7 |
| 1951 | 0.4 s; under 3.3 s waits 1.5 s; cap 6.3 s | 4.89 | 3.24 / 5.96 | 1.91 | 10.6 |
| 3832 | 0.4 s; under 2.6 s waits 1.7 s; cap 9.3 s; at 9.0 s cut at the deepest dip of the last 3.0 s (dip < 0.37 x median) | 5.04 | 1.44 / 7.56 | 1.82 | 10.8 |
| 1010 | 0.4 s; under 2.6 s waits 1.6 s; cap 8.6 s | 5.07 | 1.71 / 7.63 | 1.75 | 10.2 |
| 1677 | 0.4 s; under 2.8 s waits 1.2 s; cap 11.6 s | 5.12 | 1.12 / 7.97 | 1.57 | 9.4 |
| 1621 | 0.4 s; under 3.0 s waits 1.1 s; cap 11.6 s | 5.35 | 1.02 / 7.97 | 1.55 | 9.3 |
| 550 | 0.4 s; under 3.0 s waits 1.2 s; cap 16.7 s | 5.89 | 1.21 / 7.97 | 1.45 | 8.9 |
| 2095 | 0.4 s; under 3.2 s waits 1.2 s; cap 13.3 s | 6.14 | 1.24 / 7.97 | 1.45 | 8.9 |
| 2201 | 0.4 s; under 3.6 s waits 1.2 s; cap 12.9 s | 6.24 | 1.74 / 7.97 | 1.43 | 8.7 |
| 1581 | 0.9 s; under 1.6 s waits 1.5 s; cap 9.3 s | 7.02 | 2.04 / 9.3 | 1.09 | 6.7 |
| 2560 | 0.5 s; under 3.4 s waits 1.2 s; cap 17.5 s | 7.5 | 2.06 / 14.13 | 1.11 | 7.1 |
| 2441 | 1.1 s; under 1.4 s waits 1.4 s; cap 10.7 s | 7.75 | 3.52 / 10.0 | 1.0 | 6.2 |
| 1770 | 0.6 s; under 3.7 s waits 1.5 s; cap 12.2 s | 8.75 | 4.46 / 12.0 | 1.05 | 6.7 |
| 2888 | 0.6 s; under 3.6 s waits 1.5 s; cap 12.3 s | 8.8 | 4.5 / 12.1 | 1.05 | 6.7 |
| 3165 | 0.7 s; under 3.9 s waits 1.5 s; cap 12.2 s | 8.85 | 3.82 / 11.71 | 0.89 | 6.0 |
| 2458 | 0.7 s; under 3.9 s waits 1.5 s; cap 12.3 s | 8.95 | 3.88 / 11.78 | 0.89 | 5.8 |
| 2195 | 0.7 s; under 3.9 s waits 1.5 s; cap 12.4 s | 9.0 | 3.93 / 11.85 | 0.89 | 5.8 |
| 2317 | 0.6 s; under 3.6 s waits 1.2 s; cap 15.7 s | 9.84 | 1.99 / 14.9 | 0.93 | 6.2 |
| 1070 | 1.1 s; under 1.9 s waits 1.5 s; cap 15.2 s | 11.36 | 5.74 / 14.73 | 0.73 | 4.8 |
| 3035 | 0.7 s; under 3.0 s waits 2.0 s; cap 17.8 s | 12.3 | 3.78 / 15.88 | 0.64 | 4.7 |
| 1256 | 0.9 s; under 2.8 s waits 2.0 s; cap 18.3 s | 12.47 | 4.08 / 15.87 | 0.5 | 4.1 |
| 2158 | 1.0 s; under 3.0 s waits 2.0 s; cap 18.0 s | 12.83 | 3.87 / 16.24 | 0.57 | 4.3 |
| 2950 | 1.0 s; under 3.0 s waits 2.0 s; cap 17.8 s | 13.36 | 3.8 / 17.08 | 0.59 | 4.4 |

## Lao

| Trial | Rule | Tuning p90 | Unseen p50 / p90 | Unseen mid-sentence cuts per sentence | Unseen pieces / min |
|---|---|---:|---|---:|---:|
| A (today) | 0.9 s; 0.5 s from 8.0 s; under 2.5 s waits 1.5 s; cap 15.0 s | 8.25 | 0.89 / 8.91 | 1.12 | 7.2 |
| 2328 | 1.1 s; under 0.9 s waits 1.1 s; cap 6.0 s; at 3.6 s cut at the longest dip of the last 1.3 s (dip < 0.67 x median) | 1.38 | 1.07 / 4.22 | 3.45 | 18.5 |
| 330 | 1.0 s; under 0.6 s waits 1.0 s; cap 6.0 s; at 3.6 s cut at the longest dip of the last 1.0 s (dip < 0.58 x median) | 1.4 | 0.89 / 4.05 | 3.22 | 17.8 |
| 2371 | 1.1 s; under 0.5 s waits 1.1 s; cap 13.8 s; at 4.1 s cut at the longest dip of the last 1.6 s (dip < 0.69 x median) | 2.17 | 1.02 / 4.06 | 2.98 | 16.9 |
| 58 | 1.2 s; under 0.4 s waits 1.2 s; cap 12.4 s; at 5.5 s cut at the deepest dip of the last 2.2 s (dip < 0.73 x median) | 2.89 | 1.09 / 5.95 | 2.41 | 13.4 |
| 1225 | 1.1 s; under 0.6 s waits 1.1 s; cap 8.6 s; at 7.0 s cut at the longest dip of the last 2.8 s (dip < 0.55 x median) | 2.93 | 1.04 / 6.66 | 1.78 | 10.6 |
| 1715 | 1.1 s; under 1.1 s waits 1.1 s; cap 9.6 s; at 8.0 s cut at the deepest dip of the last 2.7 s (dip < 0.54 x median) | 3.54 | 1.07 / 7.61 | 1.49 | 9.6 |
| 42 | 1.1 s; under 1.7 s waits 1.1 s; cap 12.5 s; at 8.6 s cut at the deepest dip of the last 2.3 s (dip < 0.73 x median) | 4.33 | 0.99 / 6.64 | 1.27 | 8.4 |
| 3489 | 1.0 s; under 0.6 s waits 1.0 s; cap 15.7 s; at 9.0 s cut at the deepest dip of the last 2.6 s (dip < 0.42 x median) | 4.48 | 0.94 / 7.25 | 1.27 | 8.2 |
| 76 | 1.1 s; under 0.6 s waits 1.1 s; cap 15.4 s; at 9.5 s cut at the longest dip of the last 2.7 s (dip < 0.52 x median) | 4.74 | 1.04 / 6.62 | 1.18 | 8.0 |
| 2172 | 1.1 s; under 0.6 s waits 1.1 s; cap 14.9 s; at 9.2 s cut at the deepest dip of the last 2.7 s (dip < 0.75 x median) | 4.78 | 0.99 / 5.9 | 1.16 | 8.0 |
| 925 | 1.2 s; under 0.0 s waits 1.2 s; cap 17.5 s; at 11.8 s cut at the longest dip of the last 2.4 s (dip < 0.48 x median) | 5.11 | 1.14 / 7.75 | 0.94 | 6.4 |
| 3913 | 1.2 s; under 0.8 s waits 1.4 s; cap 12.3 s; at 12.2 s cut at the longest dip of the last 1.2 s (dip < 0.58 x median) | 5.28 | 1.14 / 7.7 | 0.94 | 6.2 |
| 636 | 1.2 s; under 1.0 s waits 1.2 s; cap 11.9 s; at 12.6 s cut at the longest dip of the last 2.6 s (dip < 0.60 x median) | 5.42 | 1.13 / 7.49 | 0.9 | 6.2 |
| 3902 | 1.2 s; under 0.2 s waits 1.2 s; cap 13.7 s; at 12.2 s cut at the longest dip of the last 1.2 s (dip < 0.59 x median) | 5.67 | 1.09 / 7.57 | 0.88 | 6.2 |
| 146 | 1.2 s; under 0.5 s waits 2.0 s; cap 14.2 s | 6.09 | 1.14 / 9.57 | 0.82 | 5.7 |
| 258 | 1.2 s; 1.2 s from 3.8 s; 0.8 s from 9.8 s; under 0.5 s waits 1.9 s; cap 14.0 s | 6.38 | 1.14 / 9.2 | 0.78 | 5.8 |
| 3870 | 1.2 s; 1.2 s from 5.5 s; 1.1 s from 10.7 s; under 0.2 s waits 1.3 s; cap 16.5 s | 8.19 | 1.12 / 9.18 | 0.76 | 5.6 |
| 3871 | 1.2 s; 1.2 s from 5.5 s; 1.1 s from 10.7 s; under 0.2 s waits 1.2 s; cap 16.6 s | 8.2 | 1.12 / 9.26 | 0.76 | 5.6 |
| 3949 | 1.2 s; 1.2 s from 5.5 s; 1.1 s from 10.6 s; under 0.8 s waits 1.3 s; cap 16.9 s | 8.23 | 1.05 / 9.47 | 0.67 | 5.2 |
| 3936 | 1.2 s; under 2.1 s waits 1.5 s; cap 16.9 s | 8.32 | 1.14 / 10.91 | 0.67 | 5.1 |
| 3892 | 1.2 s; under 0.1 s waits 1.2 s; cap 19.7 s | 10.91 | 1.09 / 8.26 | 0.67 | 5.1 |
| 2331 | 1.2 s; under 0.2 s waits 1.2 s; cap 19.9 s | 11.11 | 1.12 / 8.3 | 0.69 | 5.1 |

## Haitian Creole

| Trial | Rule | Tuning p90 | Unseen p50 / p90 | Unseen mid-sentence cuts per sentence | Unseen pieces / min |
|---|---|---:|---|---:|---:|
| A (today) | 0.9 s; 0.5 s from 8.0 s; under 2.5 s waits 1.5 s; cap 15.0 s | 12.16 | 5.06 / 11.26 | 0.96 | 6.7 |
| 48 | 0.9 s; under 3.2 s waits 2.0 s; cap 7.4 s; at 3.0 s cut at the longest dip of the last 1.0 s (dip < 0.25 x median) | 3.52 | 1.47 / 3.53 | 3.02 | 19.4 |
| 301 | 0.9 s; under 3.1 s waits 2.0 s; cap 8.3 s; at 3.3 s cut at the longest dip of the last 1.1 s (dip < 0.30 x median) | 3.82 | 1.51 / 3.83 | 2.77 | 17.9 |
| 455 | 0.9 s; under 2.9 s waits 2.0 s; cap 6.4 s; at 3.7 s cut at the longest dip of the last 1.1 s (dip < 0.55 x median) | 3.9 | 1.21 / 2.86 | 2.38 | 16.2 |
| 178 | 0.4 s; under 3.7 s waits 1.6 s; cap 6.5 s; at 3.5 s cut at the longest dip of the last 1.1 s (dip < 0.64 x median) | 4.02 | 1.72 / 4.15 | 2.54 | 16.3 |
| 306 | 1.1 s; 1.1 s from 2.3 s; under 4.0 s waits 2.0 s; cap 5.2 s; at 3.7 s cut at the longest dip of the last 1.1 s (dip < 0.30 x median) | 4.05 | 1.48 / 4.15 | 2.42 | 16.2 |
| 340 | 1.2 s; under 2.1 s waits 1.4 s; cap 8.2 s; at 3.6 s cut at the longest dip of the last 1.2 s (dip < 0.26 x median) | 4.12 | 2.05 / 4.15 | 2.6 | 16.7 |
| 628 | 0.4 s; under 2.6 s waits 1.6 s; cap 11.0 s; at 3.8 s cut at the longest dip of the last 1.6 s (dip < 0.24 x median) | 4.19 | 0.49 / 3.45 | 2.33 | 16.4 |
| 414 | 0.8 s; under 3.2 s waits 1.4 s; cap 6.6 s; at 3.8 s cut at the longest dip of the last 1.7 s (dip < 0.30 x median) | 4.31 | 1.39 / 4.37 | 2.48 | 17.0 |
| 2136 | 1.2 s; under 3.8 s waits 1.5 s; cap 10.4 s; at 4.0 s cut at the longest dip of the last 1.8 s (dip < 0.47 x median) | 4.52 | 1.48 / 3.93 | 2.21 | 16.0 |
| 712 | 0.4 s; under 2.9 s waits 1.6 s; cap 10.7 s; at 4.1 s cut at the longest dip of the last 1.7 s (dip < 0.28 x median) | 4.57 | 1.62 / 4.0 | 2.23 | 15.6 |
| 2159 | 1.1 s; under 4.0 s waits 1.5 s; cap 11.2 s; at 4.1 s cut at the longest dip of the last 1.9 s (dip < 0.55 x median) | 4.65 | 1.65 / 4.55 | 2.17 | 15.5 |
| 1110 | 0.5 s; 0.5 s from 1.1 s; 0.2 s from 3.6 s; under 3.7 s waits 1.6 s; cap 5.8 s; at 4.2 s cut at the longest dip of the last 1.1 s (dip < 0.33 x median) | 4.71 | 2.05 / 3.53 | 2.15 | 14.2 |
| 163 | 0.5 s; under 3.7 s waits 1.5 s; cap 5.8 s; at 4.4 s cut at the longest dip of the last 2.2 s (dip < 0.54 x median) | 4.97 | 1.69 / 4.35 | 2.04 | 14.6 |
| 1842 | 1.1 s; under 4.0 s waits 1.9 s; cap 11.5 s; at 4.5 s cut at the longest dip of the last 2.3 s (dip < 0.30 x median) | 5.05 | 2.15 / 4.59 | 2.1 | 14.5 |
| 581 | 0.4 s; under 3.6 s waits 1.6 s; cap 5.0 s | 5.2 | 2.46 / 4.92 | 1.81 | 12.0 |
| 160 | 0.5 s; under 4.0 s waits 1.6 s; cap 5.0 s; at 7.5 s cut at the longest dip of the last 1.0 s (dip < 0.57 x median) | 5.22 | 2.52 / 5.15 | 1.81 | 11.9 |
| 1436 | 0.7 s; 0.7 s from 4.3 s; 0.2 s from 7.6 s; under 3.8 s waits 1.5 s; cap 5.1 s; at 4.9 s cut at the longest dip of the last 2.8 s (dip < 0.31 x median) | 5.46 | 1.88 / 5.25 | 1.77 | 13.2 |
| 1413 | 0.6 s; 0.6 s from 4.8 s; under 4.0 s waits 1.7 s; cap 5.2 s; at 6.2 s cut at the longest dip of the last 1.2 s (dip < 0.30 x median) | 5.58 | 2.56 / 5.78 | 1.54 | 10.3 |
| 1230 | 0.6 s; under 4.0 s waits 1.6 s; cap 5.1 s | 5.64 | 1.03 / 5.71 | 1.5 | 10.4 |
| 3579 | 0.8 s; 0.8 s from 2.5 s; 0.3 s from 5.5 s; under 3.6 s waits 1.9 s; cap 5.7 s | 6.08 | 2.78 / 8.48 | 1.29 | 8.6 |
| 1255 | 0.5 s; 0.5 s from 3.1 s; under 3.6 s waits 1.6 s; cap 5.8 s | 6.2 | 0.45 / 6.63 | 1.27 | 9.3 |
| 2026 | 0.8 s; 0.8 s from 4.6 s; 0.2 s from 6.0 s; 0.2 s from 9.3 s; under 3.6 s waits 1.6 s; cap 5.8 s | 6.37 | 0.79 / 6.63 | 1.29 | 9.3 |
| 975 | 0.4 s; under 3.9 s waits 1.6 s; cap 5.9 s; at 11.7 s cut at the longest dip of the last 1.0 s (dip < 0.32 x median) | 6.47 | 1.2 / 8.33 | 1.25 | 9.1 |
| 580 | 0.4 s; under 2.9 s waits 1.6 s; cap 11.6 s; at 11.6 s cut at the longest dip of the last 1.5 s (dip < 0.26 x median) | 6.5 | 0.37 / 8.12 | 1.15 | 8.9 |
| 2725 | 0.4 s; 0.4 s from 1.7 s; 0.3 s from 5.5 s; under 3.1 s waits 1.6 s; cap 11.4 s | 6.68 | 0.32 / 8.09 | 1.1 | 8.7 |
| 537 | 0.4 s; under 3.2 s waits 1.6 s; cap 11.7 s; at 11.6 s cut at the longest dip of the last 1.2 s (dip < 0.55 x median) | 6.69 | 0.4 / 8.12 | 1.06 | 8.3 |
| 2119 | 0.4 s; 0.4 s from 2.4 s; 0.3 s from 4.8 s; 0.2 s from 6.5 s; under 3.1 s waits 1.6 s; cap 10.6 s | 7.69 | 0.31 / 8.04 | 1.12 | 8.8 |
| 2129 | 0.4 s; 0.4 s from 2.5 s; 0.3 s from 5.1 s; 0.2 s from 7.2 s; under 3.1 s waits 1.6 s; cap 11.4 s | 7.7 | 0.31 / 7.83 | 1.15 | 8.9 |
| 1355 | 0.6 s; 0.6 s from 2.0 s; 0.3 s from 4.8 s; 0.3 s from 8.8 s; under 3.4 s waits 1.6 s; cap 12.0 s | 7.95 | 0.65 / 8.5 | 1.15 | 8.6 |
| 3702 | 1.1 s; 1.1 s from 2.1 s; 0.2 s from 7.2 s; under 3.2 s waits 1.9 s; cap 10.3 s | 8.46 | 3.66 / 9.94 | 0.92 | 6.8 |
| 496 | 1.2 s; under 3.4 s waits 1.5 s; cap 8.6 s; at 7.8 s cut at the longest dip of the last 1.2 s (dip < 0.32 x median) | 8.64 | 2.77 / 8.6 | 1.08 | 7.8 |
| 595 | 1.2 s; under 3.1 s waits 1.5 s; cap 8.3 s; at 11.8 s cut at the longest dip of the last 1.5 s (dip < 0.26 x median) | 8.84 | 2.52 / 9.13 | 0.98 | 7.2 |
| 2340 | 1.2 s; under 3.6 s waits 1.5 s; cap 8.5 s | 9.27 | 2.38 / 8.96 | 1.0 | 7.3 |
| 570 | 1.2 s; under 3.6 s waits 1.5 s; cap 9.1 s; at 11.7 s cut at the longest dip of the last 1.5 s (dip < 0.26 x median) | 9.87 | 2.58 / 9.84 | 0.98 | 6.8 |
| 568 | 1.2 s; under 3.6 s waits 1.5 s; cap 9.3 s; at 11.6 s cut at the longest dip of the last 1.5 s (dip < 0.26 x median) | 10.07 | 2.38 / 9.65 | 0.98 | 6.8 |
| 3204 | 1.1 s; 1.1 s from 5.8 s; 0.2 s from 8.3 s; 0.2 s from 10.5 s; under 3.5 s waits 1.9 s; cap 10.3 s | 10.46 | 4.73 / 10.63 | 0.9 | 6.2 |
| 1092 | 1.2 s; under 4.0 s waits 1.9 s; cap 10.8 s | 11.18 | 2.78 / 11.03 | 0.81 | 5.8 |
| 856 | 1.2 s; under 4.0 s waits 1.9 s; cap 11.5 s; at 14.3 s cut at the longest dip of the last 1.0 s (dip < 0.65 x median) | 11.88 | 3.18 / 11.51 | 0.79 | 5.7 |
