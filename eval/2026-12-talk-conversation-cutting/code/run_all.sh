#!/bin/zsh
# From the work folder: every recorded stream (rec/), the arms for its direction (drive, built from the app's
# FastPhrases.swift and Drive.swift: xcrun swiftc -parse-as-library -O -o drive FastPhrases.swift Drive.swift), then
# their translations (replay.sh).
C=${0:A:h}
arms() {  # $1 source, $2 target
  local a="sentence"
  case "$1-$2" in
    es-en|fr-en) a="$a boundary breath clause" ;;
    en-es|en-fr) a="$a clause" ;;
    en-de|en-ko|en-vi|en-ar|vi-en|ar-en) a="$a room clause" ;;
  esac
  echo $a
}
mkdir -p cuts rep
: > jobs.txt
for r in rec/*.json; do
  b=${r:t:r}; conv=${b%_*}; src=${b##*_}; pair=${conv%_c*}; x=${pair#en-}
  tgt=$([[ $src == en ]] && echo $x || echo en)
  for arm in $(arms $src $tgt); do
    c=cuts/${b}__$arm.json
    [[ -s $c ]] || ./drive $r audio/$b.wav $arm $c >/dev/null
    [[ -s rep/${b}__$arm.json ]] || echo "$c $tgt rep/${b}__$arm.json" >> jobs.txt
  done
done
$C/replay.sh < jobs.txt
