"""Online lyrics (lrclib.net): find swear words that Whisper misheard.

lyrics.py fetch SONG_DIR            download the lyrics
lyrics.py check SONG_DIR OUT_DIR    note missed words in manual.json and delete those clean copies, so they get redone
"""
import json, re, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
from difflib import SequenceMatcher
from pathlib import Path
import muteforge as N

YT = re.compile(r"\[([\w-]{11})\]\.mp3$")          # YouTube id in the file name


def tags(f):
    j = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:format_tags=title,artist", "-of", "json", str(f)],
                                  capture_output=True, text=True).stdout)["format"]
    t = {k.lower(): v for k, v in j.get("tags", {}).items()}
    return t.get("artist", ""), t.get("title", f.stem), float(j["duration"])


def tidy(x):
    x = re.sub(r"[\(\[（【][^\)\]）】]*[\)\]）】]", " ", x)
    x = re.sub(r"(?i)\b(official|video|audio|lyrics?|visualizer|prod\.?.*|hd|4k)\b.*", "", x)
    return re.sub(r"\s+", " ", re.split(r"[|｜]", x)[0]).strip(" -")


def search(q):
    """-> results, or None if the site could not be reached"""
    for k in range(6):
        time.sleep(1.2)                            # be polite, the site is free
        try:
            url = "https://lrclib.net/api/search?" + urllib.parse.urlencode({"q": q})
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "MuteForge/1.0"}), timeout=20) as r: return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429: return []
            time.sleep(10 * (k + 1))
        except Exception: time.sleep(5)


def fetch(folder):
    out = N.HERE / "lyrics"; out.mkdir(exist_ok=True); plain = lambda x: re.sub(r"\W", "", x.lower())
    for f in sorted(folder.glob("*.mp3")):
        i = YT.search(f.name); o = out / ((i[1] if i else f.stem) + ".json")
        if o.exists(): continue
        artist, t, dur = tags(f)
        if dur > 900: continue
        t = tidy(t); title = t.split(" - ", 1)[-1]; first = re.split(r",|&| x | X ", artist)[0].strip(); best, failed = None, False
        for q in dict.fromkeys(([t] if " - " in t else []) + [f"{first} {re.split(r'(?i) f(?:ea)?t.? ', title)[0]}"]):
            r = search(q)
            if r is None: failed = True; continue
            ok = [x for x in r if x.get("plainLyrics") and plain(title)[:6] in plain(x.get("trackName") or "")]
            if ok: best = min(ok, key=lambda x: abs((x["duration"] or 0) - dur)); break
        if best or not failed: o.write_text(json.dumps(dict(song=f.name, plain=best and best["plainLyrics"]), ensure_ascii=False))


flat = lambda w: re.sub(r"[^\w*]", "", N.norm(w))

def sound(w):
    """Rough spelling-independent form: Kachpa/Kahba -> kaba, Jarak/Yarak -> iarak."""
    w = flat(w).translate(str.maketrans("çğıöüßyjzcqpdvë", "cgiousiisk" "k" "btfe"))
    return re.sub(r"(.)\1+", r"\1", re.sub(r"kh|ck|gh", "k", re.sub(r"(?<=[aeiou])(kh|h)(?=[bptkl])", "", w.replace("skh", "s"))))


def align(A, B):
    """Global alignment of two word lists by similarity -> [(i, j or None, similarity)]"""
    memo = {}
    def sim(x, y):
        if (x, y) not in memo:
            memo[x, y] = 1.0 if x == y else 0.0 if not set(x) & set(y) else SequenceMatcher(None, x, y, autojunk=False).ratio()
        return memo[x, y]
    n, m, gap = len(A), len(B), -0.35
    H = [[gap * j for j in range(m + 1)]]; T = [bytearray([2]) * (m + 1)]
    for i in range(1, n + 1):
        prev, row, t = H[-1], [gap * i], bytearray(m + 1); t[0] = 1; x = A[i - 1]
        for j in range(1, m + 1):
            d, u, l = prev[j - 1] + 2 * sim(x, B[j - 1]) - .8, prev[j] + gap, row[j - 1] + gap
            if d >= u and d >= l: row.append(d)
            elif u >= l: row.append(u); t[j] = 1
            else: row.append(l); t[j] = 2
        H.append(row); T.append(t)
    i, j, out = n, m, [None] * n
    while i:
        k = T[i][j] if j else 1
        if k == 0: i -= 1; j -= 1; out[i] = (j, sim(A[i], B[j]))
        elif k == 1: i -= 1; out[i] = (None, j)       # j = where it would sit
        else: j -= 1
    return out


VOCAB = set()                                      # every harmless word in any of the lyrics
def load_vocab():
    for f in (N.HERE / "lyrics").glob("*.json"):
        for w in re.findall(r"[^\s,.!?\"()]+", json.loads(f.read_text())["plain"] or ""):
            if not N.is_bad(w, "de") and not N.is_bad(w, "en"): VOCAB.add(flat(w))


def check(r, ly):
    if not VOCAB: load_vocab()
    lines = [l for l in ly["plain"].splitlines() if l.strip() and not re.match(r"\s*[\[(].*[\])]\s*$", l)]
    L = [w for l in lines for w in re.findall(r"[^\s\-–—/,.!?\"„“”()]+", l) if flat(w)]
    muted = [m[:2] for m in r.get("muted", [])]; new, unsure, forms, best = [], [], {}, 0
    idx = [w[0] for w in N.bad_words([(i, i, w) for i, w in enumerate(L)], r["language"])]
    covered = lambda s, e: any(a - .15 < (s + e) / 2 < b + .15 for a, b in muted + [x[:2] for x in new])
    for W in r["words"]:                           # voice alone, then full song
        W = [w for w in W if flat(w[2])]
        if len(L) < 20 or len(W) < 20: continue
        al = align([sound(w) for w in L], [sound(w[2]) for w in W])
        fit = sum(1 for j, q in al if j is not None and q >= .6) / len(L); best = max(best, fit)
        if fit < .45: continue
        for i in idx:
            j, q = al[i]
            if j is None: unsure.append(L[i]); continue
            near = [al[k] for k in range(max(0, i - 4), min(len(L), i + 5)) if k != i]
            if sum(1 for x, y in near if x is not None and y >= .6 and abs(x - j) < 8) < 3: unsure.append(L[i]); continue
            s, e, h = W[j]
            if len(flat(L[i])) <= 2 and q < .75: unsure.append(L[i]); continue   # 'ho' is not 'hold'
            if q < .75 and flat(h) in {flat(w) for w in L[max(0, i - 6):i + 7]} and flat(h) != flat(L[i]): unsure.append(L[i]); continue   # that word belongs to a neighbour
            if q >= .55 and len(flat(h)) > 2 and flat(h) not in VOCAB: forms.setdefault(flat(h), L[i])
            if not covered(s, e): new.append([round(max(0, s - .06), 2), round(min(e, s + 1.2) + .06, 2), L[i], h])
        for s, e, h in W:                          # same misheard spelling elsewhere in this song
            if flat(h) in forms and not covered(s, e): new.append([round(max(0, s - .06), 2), round(min(e, s + 1.2) + .06, 2), forms[flat(h)] + " (again)", h])
    return dict(same=round(best, 2), swears=len(idx), new=sorted(new), unsure=unsure) if best else None


def apply(folder, out):
    done = {}
    for l in open(out / "report.jsonl"): r = json.loads(l); done[r["song"]] = r
    man = N.HERE / "manual.json"; M = json.loads(man.read_text()) if man.exists() else {}; compared = redo = 0
    for f in sorted((N.HERE / "lyrics").glob("*.json")):
        ly = json.loads(f.read_text()); r = done.get(ly["song"]); clean = out / folder.name / ly["song"]
        if not ly["plain"] or not r or not clean.exists() or not YT.search(ly["song"]): continue
        c = check(r, ly)
        if not c or c["same"] < .45: continue      # other lyrics, or Whisper understood too little
        compared += 1
        if c["new"]:
            M[f.stem] = M.get(f.stem, []) + [[a, b] for a, b, *_ in c["new"]]; clean.unlink(); redo += 1
    man.write_text(json.dumps(M)); print(f"Lyrics: {compared} songs compared, {redo} to redo", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "fetch": fetch(Path(sys.argv[2]))
    else: apply(Path(sys.argv[2]), Path(sys.argv[3]))
