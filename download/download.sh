#!/bin/bash
# Safe to rerun: songs listed in done.txt are skipped.
# Usage: download.sh list.txt [target folder] [parallel downloads, default 5]
[ -n "$1" ] || { echo 'usage: bash download.sh list.txt ["/target/folder"]'; exit 1; }
LIST=$(realpath "$1")
cd "$(dirname "$0")" || exit 1
OUT=${2:-.}; N=${3:-5}
[ -f "$LIST" ] || { echo "List not found: $LIST"; exit 1; }
BLOCK="not a bot|rate-limited|HTTP Error 429|try again later"
ids() { grep -oP '(v=|youtu\.be/|shorts/)\K[\w-]{11}' "$LIST" | awk '!s[$0]++'; }
rm -f log[0-9]*.txt; touch done.txt
pids=()
for ((r=0; r<N; r++)); do
  yt-dlp --ignore-config --js-runtimes node --no-playlist --ignore-errors \
    -f 'ba[audio_channels<=2]/ba/b' -x --audio-format mp3 --audio-quality 320K \
    --embed-metadata --embed-thumbnail --convert-thumbnails jpg \
    --download-archive done.txt --sleep-interval 1 --max-sleep-interval 2 \
    --no-progress -P "$OUT" -o '%(title).180B [%(id)s].%(ext)s' \
    -a <(ids | awk -v n="$N" -v r="$r" 'NR%n==r {print "https://www.youtube.com/watch?v=" $0}') \
    > "log$r.txt" 2>&1 &
  pids+=($!)
done
while [ -n "$(jobs -rp)" ]; do
  if [ "$(cat log[0-9]*.txt | grep -E '^ERROR' | grep -ciE "$BLOCK")" -ge 3 ]; then
    echo "STOPPED: YouTube is blocking requests. Wait an hour, then rerun."
    kill "${pids[@]}"; break
  fi
  sleep 5
done
wait
echo "Done: $(ids | grep -cFf <(cut -d' ' -f2 done.txt)) of $(ids | wc -l)"
cat log[0-9]*.txt | grep '^ERROR'
exit 0
