#!/bin/bash
# bash clean.sh SONGS [OUTPUT] : SONGS is a folder of MP3s or one MP3. Output: a "Clean" folder next to it.
H="$(dirname "$(readlink -f "$0")")"; PY="$H/venv/bin/python"
[ -e "$1" ] || { echo 'usage: bash clean.sh "/path/to/songs" ["/path/to/output"]'; exit 1; }
[ -e "$H/venv/.ready" ] || bash "$H/install.sh" || exit 1
IN="$(realpath "$1")"; OUT="$(realpath -m "${2:-$(dirname "$IN")/Clean}")"

clean(){                                   # exit code 75 = graphics memory full: start again, finished songs are skipped
  for try in $(seq 15); do "$PY" "$H/src/muteforge.py" "$IN" --out "$OUT" ${ALSO:+--also "$ALSO"}; c=$?; [ $c = 75 ] || return $c; sleep 5; done; return 1
}

if [ -d "$IN" ]; then "$PY" "$H/src/lyrics.py" fetch "$IN" & fi
clean || { kill %1 2>/dev/null; echo "Something went wrong, see above."; exit 1; }
if [ -d "$IN" ]; then
  echo "Comparing with online lyrics..."; wait
  "$PY" "$H/src/lyrics.py" check "$IN" "$OUT" && clean || exit 1
fi
echo "Finished. Your clean songs are in: $OUT"
