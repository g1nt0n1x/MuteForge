#!/usr/bin/env python3
"""Mute swear words in songs: only the voice fades out, the music keeps playing.

1. A light separator (HTDemucs) isolates the voice, just to hear the words clearly.
2. Whisper (loaded through WhisperForge) finds swear words in the voice and in the full song.
3. A high-quality separator (BS-Roformer) runs only on the seconds that get muted.
4. The result is listened to again; surviving words are muted wider.
Songs without swearing are copied unchanged. Originals are never changed. GPU only.
"""
import argparse, json, logging, os, re, shutil, subprocess, sys, time, traceback, types, unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np

# audio-separator imports diffq at start-up, but only quantized Demucs models use it.
try:
    import diffq  # noqa: F401
except ImportError:
    _d = types.ModuleType("diffq")
    _d.DiffQuantizer = type("DiffQuantizer", (), {})
    _d.UniformQuantizer = type("UniformQuantizer", (), {})
    _d.restore_quantized_state = None
    sys.modules["diffq"] = _d

if not shutil.which("gcc") and (Path(__file__).resolve().parent / "zigcc").exists():
    os.environ.setdefault("CC", str(Path(__file__).resolve().parent / "zigcc"))   # compiler for torch.compile
import torch, torchaudio
import whisperforge as wf

HERE = Path(__file__).resolve().parent.parent      # models/, lyrics/ and the optional lists live here
SR = 44100
CHUNK = 352800                                     # 8 s, the size BS-Roformer was trained on
EDGE = SR // 2                                     # its output is weaker at chunk edges

# Regexes must match the whole word. EN applies to every song; others only to their language.
EN = r"""\w*fuck\w* fuk\w* motherf\w* mothaf\w* muhfuck\w* \w*shit(s|ty|tin|ting|ted|ter|head)? bitch\w* biatch
 nigg\w* niqq\w* pussy pussies pussys cunt\w* cock(s|sucker\w*)? whore\w* slut\w* hoe hoes thot\w* titties tits
 asshole\w* (bad|dumb|jack|punk|bitch|broke|fat|lame|weak|smart|kick|freaky|dead|big|ugly)ass(es)? dickhead\w* fag fags faggot\w* wtf stfu bastard\w* cum cumming""".split()
EN_ONLY = r"ass asses dick dicks".split()          # "dick" and "Ass" are harmless German words
LANG = {
 "de": r"""\w*fick\w* \w*gefickt\w* \w*schei(ß|ss)\w* \w*hurens\w* huren?\w* nutten?\w* \w*fotzen?\w* schlampen?\w*
  wichs\w* \w*(?<![mhbp])arsch\w* \w*(?<!m)ärsche\w* missgeburt\w* schwanz schwänze muschis? spasti\w* kahb[ae]\w* kahpe\w*""".split(),
 "sq": r"""kurv\w* qi(j|fsh|vsh)\w* qi qim qire qirë qifte kari|karin|karit pidh\w* piçk\w* mut muti mutin byth\w* bytha
  robqi\w* pusht pushti pushta pushtat qirje\w* picka\w* pickë\w* ku[çq]k[aeë]\w* bushtë?r\w* lavire\w* lavirja\w* zusk[aë]\w*
  peder\w* rrotkar\w* dhjer\w* dhjes\w* dhjef\w* shurr\w* mutë\w* jeb(em|o|i|iga|ote|at\w*) """.split(),
 "tr": r"""sik(i|t|e|m|ş)\w* siktir\w* amk amına amini amcık\w* orospu\w* piç\w* göt(?!ür)\w* yarra\w* kahpe\w* """.split(),
}
# Turkish, Arabic and Balkan insults common in German, Albanian and Turkish rap, with Whisper's misspellings.
SHARED = r"""piç piçler\w* kahb\w* qahb\w* kachb\w* kahpe\w* amk amına siktir\w* orospu\w* kurv[aeë]\w* kurw\w*
 s(ch|h)armut\w* [yj]arr?a(k|ck|g|ğ)\w{0,4} sikik\w* sikeyim sikerim siker ibne\w* pezevenk\w*""".split()
# "du piç" is often written down as "du Pitch" or "du Peach".
PIC, BEFORE_PIC = {"pic", "pitch", "pitsch", "peach", "pietsch"}, {"du", "ihr", "dieser", "diesen", "kleiner", "paar"}
# Ordinary words the wildcards above would catch by accident.
SAFE = set("""niggro nigro class glass grass pass bass brass mass compass sass trespass harass embarrass bypass surpass overpass
 underpass lass hourglass amass classes glasses passes masses basses molasses sikke sikayet götür götürür götürdü""".split())


def norm(w):
    w = unicodedata.normalize("NFC", w).lower().replace("’", "'")
    return re.sub(r"^[^\w*]+|[^\w*]+$", "", w)


def is_bad(word, lang):
    pats = EN + LANG.get(lang, []) + (SHARED if lang in LANG else []) + ([] if lang == "de" else EN_ONLY) + (["ho", "ho's"] if lang == "en" else [])
    w = norm(word)
    for part in {w, *w.split("-")}:
        if not part or part in SAFE or part.removesuffix("'s") in SAFE:
            continue
        if re.search(r"\w\*+\w*", part):           # Whisper sometimes self-censors: f***
            return True
        if any(re.fullmatch(p, part) or re.fullmatch(p, part.removesuffix("'s")) for p in pats):
            return True
    return False


def bad_words(words, lang):
    out = []
    for i, w in enumerate(words):
        pic = lang in LANG and i and norm(w[2]) in PIC and norm(words[i - 1][2]) in BEFORE_PIC
        if pic or is_bad(w[2], lang): out.append(w)
    return out


def manual_spans(name):
    """Extra mutes reported by ear: manual.json maps a YouTube id to [[start, end], ...] in seconds."""
    f, i = HERE / "manual.json", re.search(r"\[([\w-]{11})\]\.mp3$", name)
    return json.loads(f.read_text()).get(i[1], []) if f.exists() and i else []


def excluded(name):
    """Songs the user never wants (exclude.json): YouTube ids, or artists named before the title or as a feature."""
    f = HERE / "exclude.json"; x = json.loads(f.read_text()) if f.exists() else {}
    lead, feat = name.split(" - ")[0] if " - " in name else "", " ".join(re.findall(r"(?i)\b(?:ft|feat|featuring)\b\.?(.*)", name))
    return any(f"[{i}]" in name for i in x.get("ids", [])) or any(re.search(rf"(?i)\b{re.escape(a)}\b", lead + " | " + feat) for a in x.get("artists", []))


def refine(t, env, hop, back, fwd):
    """Move an edge to the quietest nearby moment in the voice."""
    a, b = max(0, int((t - back) / hop)), min(len(env), int((t + fwd) / hop) + 1)
    return (a + int(np.argmin(env[a:b]))) * hop if b > a else t


def spans_from(hits, voc):
    hop = 0.005; n = int(hop * SR)
    mono = voc.mean(1); m = len(mono) // n
    env = np.sqrt((mono[:m * n].reshape(m, n) ** 2).mean(1))
    env = np.convolve(env, np.ones(5) / 5, "same")
    out = []
    for s, e, _ in sorted(hits):
        e = min(max(e, s + 0.12), s + 1.5)
        s, e = refine(s, env, hop, 0.10, 0.02), refine(e, env, hop, 0.02, 0.10)
        if out and s - out[-1][1] < 0.06:
            out[-1][1] = max(e, out[-1][1])
        else:
            out.append([s, e])
    return out


def merge(spans):
    out = []
    for s, e in sorted(spans):
        if out and s - out[-1][1] < 0.06: out[-1][1] = max(e, out[-1][1])
        else: out.append([s, e])
    return out


def mask_of(spans, n, fade):
    m = np.zeros(n); f = int(fade * SR)
    ramp = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, f))
    for s, e in spans:
        a, b = max(0, int(s * SR)), min(n, int(e * SR))
        seg = np.ones(max(b - a, 0)); k = min(f, len(seg) // 3)
        r = ramp if k == f else 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, max(k, 1)))
        if k: seg[:k] = r[:k]; seg[-k:] = r[:k][::-1]
        m[a:b] = np.maximum(m[a:b], seg)
    return m[:, None]


def audible(w, voc, vout):
    """Is more than a trace (-30 dB) of the voice left where Whisper heard this word?"""
    a, b = int(max(0, w[0] - 0.03) * SR), int((min(w[1], w[0] + 1.2) + 0.03) * SR)
    y = vout[a:b]
    return len(y) > 0 and (y ** 2).mean() > 1e-3 * (voc ** 2).mean()


def decode(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-vn", "-ac", "2", "-ar", str(SR),
                          "-f", "f32le", "-"], check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, 2)


def encode(audio, src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.stem + ".part.mp3")
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-",
                    "-i", str(src), "-map", "0:a", "-map", "1:v?", "-map_metadata", "1", "-c:v", "copy",
                    "-c:a", "libmp3lame", "-q:a", "0", "-id3v2_version", "3", str(tmp)],
                   input=audio.astype(np.float32).tobytes(), check=True)
    tmp.replace(dst)


class Models:
    def __init__(self, whisper):
        from audio_separator.separator import Separator
        from audio_separator.separator.uvr_lib_v5.demucs.apply import apply_model, demucs_segments
        from audio_separator.separator.uvr_lib_v5.demucs.pretrained import get_model
        import audio_separator.separator.uvr_lib_v5 as uvr   # checkpoints refer to a top-level "demucs"
        sys.path.append(str(Path(uvr.__path__[0])))
        sep = Separator(log_level=logging.ERROR, model_file_dir=str(HERE / "models"), output_dir="/tmp")
        if sep.torch_device.type != "cuda":
            sys.exit("STOPPED: voice separation is not on the GPU")
        sep.download_model_files("htdemucs.yaml")
        self.demucs = demucs_segments("Default", get_model(name="htdemucs", repo=HERE / "models")).cuda().eval()
        self.apply = apply_model
        sep.load_model("model_bs_roformer_ep_317_sdr_12.9755.ckpt")
        self.roformer = sep.model_instance.model_run
        try:                                       # optimise for this GPU: about 45% faster, same sound
            for layer in self.roformer.layers:
                for block in layer: block.compile()
            self.fine_voice(np.zeros((CHUNK, 2), np.float32))
        except Exception as ex:
            for layer in self.roformer.layers:
                for block in layer: block._compiled_call_impl = None
            print(f"note: running without GPU optimisation ({type(ex).__name__})", flush=True)
        self.whisper, batched = wf.load_model(whisper)
        if not batched:
            sys.exit("STOPPED: Whisper could not start on the GPU")

    @torch.inference_mode()
    def quick_voice(self, mix):
        x = torch.from_numpy(mix.T.copy()).cuda()
        r = x.mean(0); mu, sd = r.mean(), r.std() + 1e-8
        with torch.autocast("cuda", torch.float16):
            o = self.apply(self.demucs, ((x - mu) / sd)[None], shifts=0, split=True, overlap=0.1, device="cuda")[0].float()
        return (o[self.demucs.sources.index("vocals")] * sd).cpu().numpy().T

    @torch.inference_mode()
    def fine_voice(self, part):
        x = torch.from_numpy(part.T.copy()).cuda()
        g = max(1.0, float(x.abs().max()))
        with torch.autocast("cuda", torch.float16):
            return (self.roformer((x / g)[None])[0].float() * g).cpu().numpy().T

    def words(self, audio, lang, clips=None):
        mono = torch.from_numpy(audio.mean(1).copy()).cuda()
        a16 = torchaudio.functional.resample(mono, SR, 16000).cpu().numpy()
        del mono
        torch.cuda.empty_cache()                   # hand unused graphics memory to Whisper
        kw = dict(clip_timestamps=[dict(start=s, end=e) for s, e in clips], vad_filter=False) if clips else dict(vad_filter=True)
        segs, info = self.whisper.transcribe(a16, language=lang, beam_size=5, batch_size=8, word_timestamps=True,
                                             condition_on_previous_text=False, **kw)
        return [(w.start, w.end, w.word.strip()) for s in segs for w in (s.words or [])], info.language


class FineVoice:
    """High-quality voice, computed only where it is needed."""
    def __init__(self, models, mix, quick):
        self.models, self.mix, self.voc = models, mix, quick.copy()
        self.done = np.zeros(len(mix), bool); self.chunks = 0

    def ensure(self, spans):
        n = len(self.mix)
        for s, e in sorted(spans):
            a, b = max(0, int(s * SR)), min(n, int(e * SR))
            while a < b and not self.done[a:b].all():
                a += int(np.argmin(self.done[a:b]))
                w = max(0, min(a - SR, n - CHUNK))
                part = self.mix[w:w + CHUNK]
                v = self.models.fine_voice(np.pad(part, ((0, CHUNK - len(part)), (0, 0))))[:len(part)]
                lo = 0 if w == 0 else EDGE
                hi = len(part) if w + CHUNK >= n else CHUNK - EDGE
                new = ~self.done[w + lo:w + hi]    # keep what an earlier chunk already gave
                self.voc[w + lo:w + hi][new] = v[lo:hi][new]
                self.done[w + lo:w + hi] = True
                self.chunks += 1


class Repeats:
    """Finds exact copies of a muted word elsewhere in the song (copy-pasted choruses)."""
    R, PAD = 4000, 0.4

    def __init__(self, quick):
        y = torchaudio.functional.resample(torch.from_numpy(quick.mean(1).copy()).cuda(), SR, self.R)
        self.y, self.n, self.seen = y, len(y) + 8 * self.R, []
        self.F = torch.fft.rfft(y, self.n)
        self.E = torch.cumsum(torch.cat([y.new_zeros(1), y ** 2]).double(), 0)

    @torch.inference_mode()
    def find(self, spans):
        out = []
        for s, e in spans:
            if any(abs(s - q) < 0.05 for q in self.seen): continue
            self.seen.append(s)
            a, b = max(0, int((s - self.PAD) * self.R)), min(len(self.y), int((min(e, s + 6) + self.PAD) * self.R))
            t = self.y[a:b] - self.y[a:b].mean(); L = len(t)
            if L < self.R // 2 or float(t.norm()) < 1e-3: continue
            c = torch.fft.irfft(self.F * torch.fft.rfft(t, self.n).conj(), self.n)[:len(self.y) - L]
            loud = (self.E[L:] - self.E[:-L])[:len(c)].float()
            c = c / (loud.clamp_min(1e-6).sqrt() * t.norm())
            c[loud < 0.1 * float(t.norm()) ** 2] = 0        # ignore near-silence
            while len(c) and len(out) < 200:
                i = int(c.argmax())
                if float(c[i]) < 0.9: break                  # only real copies, not similar words
                c[max(0, i - self.R // 4):i + self.R // 4] = 0
                shift = (i - a) / self.R
                if abs(shift) > 0.3: out.append([s + shift, e + shift])
        return out


def clean(mix, m, lang, manual=(), also=None):
    """-> (cleaned audio or None, report)"""
    t = [time.time()]
    quick = m.quick_voice(mix); t.append(time.time())
    w1, lang = m.words(quick, lang)
    w2, _ = m.words(mix, lang); t.append(time.time())
    hits = bad_words(w1, lang) + bad_words(w2, lang)
    also = None if also == lang else also          # mixed songs: listen in a second language as well
    if also:
        w3 = m.words(quick, also)[0]; hits += bad_words(w3, also)
    rep = dict(language=lang, words_heard=len(w1), muted_spans=0, muted_seconds=0, found_in_last_check=0)
    out, ncopies = None, 0
    if hits or manual:
        fine, forced, clips, rounds = FineVoice(m, mix, quick), [list(x) for x in manual], None, []
        rep_search = Repeats(quick)
        for k in range(4):
            fine.ensure([[s - 0.3, min(e, s + 1.5) + 0.3] for s, e, _ in hits] + forced)
            voc = fine.voc
            spans = merge(spans_from(hits, voc) + forced)
            copies = [c for c in rep_search.find(spans) if not any(s <= c[0] + 0.05 and c[1] - 0.05 <= e for s, e in spans)]
            forced += copies; ncopies += len(copies)
            spans = merge(spans + copies)
            fine.ensure(spans)
            mask = mask_of(spans, len(mix), 0.025).astype(np.float32)
            out, rest = mix - fine.voc * mask, fine.voc * (1 - mask)
            heard = [w for x in (rest, out) for w in bad_words(m.words(x, lang, clips)[0], lang)]
            if also: heard += bad_words(m.words(rest, also, clips)[0], also)
            left = [w for w in heard if audible(w, voc, rest)]
            rounds.append([(round(s, 2), w) for s, _, w in left])
            if not left or k == 3: break
            forced += [[max(0, s - 0.08), min(e, s + 1.2) + 0.08] for s, e, _ in left]
            clips = merge([[max(0, s - 6), min(len(mix) / SR, e + 6)] for s, e, _ in left])
            clips = [[a, min(a + 29, e)] for s, e in clips for a in np.arange(s, e, 27)]
        rep.update(muted_spans=len(spans), muted_seconds=round(sum(e - s for s, e in spans), 1),
                   found_in_last_check=len(left), copies_found=ncopies, check_rounds=rounds, fine_chunks=fine.chunks,
                   muted=[(round(s, 2), round(e, 2), " ".join(w for x, y, w in sorted(set(hits)) if s - .15 <= x <= e))
                          for s, e in spans])
    t.append(time.time())
    rep["seconds"] = dict(zip(("quick_voice", "listen", "mute_and_check"), np.diff(t).round(1).tolist()))
    rep["words"] = [[[round(float(s), 2), round(float(e), 2), w] for s, e, w in x] for x in (w1, w2)]
    rep["transcript"] = " ".join(w for *_, w in w1)
    if also: rep["also"], rep["also_words"] = also, [[round(float(s), 2), round(float(e), 2), w] for s, e, w in w3]
    return out, rep


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--language", default=None, help="en, de, sq, tr ... (default: detect)")
    ap.add_argument("--also", default=None, help="listen in this language too when another one is detected")
    ap.add_argument("--model", default="large-v3-turbo", help="Whisper model")
    ap.add_argument("--max-minutes", type=float, default=15, help="skip longer files")
    a = ap.parse_args()
    if not torch.cuda.is_available():
        sys.exit("STOPPED: no usable NVIDIA GPU")
    files = []
    for p in a.inputs:
        p = p.resolve()
        files += [(f, p.parent) for f in wf.find_media_files(p, {".mp3"})] if p.is_dir() else [(p, p.parent)]
    todo = [(f, a.out / f.relative_to(b)) for f, b in files]
    failfile = a.out / "failed.json"               # songs that failed: retried last, given up after 2 tries
    fails = json.loads(failfile.read_text()) if failfile.exists() else {}
    todo = [(f, o) for f, o in todo if not o.exists() and not excluded(f.name) and fails.get(f.name, 0) < 2]
    todo.sort(key=lambda x: fails.get(x[0].name, 0))
    print(f"{len(files)} songs, {len(todo)} to do", flush=True)
    if not todo: return
    a.out.mkdir(parents=True, exist_ok=True)
    torch.cuda.set_per_process_memory_fraction(0.45)   # keep the rest free for Whisper
    m = Models(a.model); start = time.time()

    def load(src):
        d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                  str(src)], check=True, capture_output=True, text=True).stdout)
        return decode(src) if d <= a.max_minutes * 60 else None

    # Read the next song and write the last one while the GPU works on the current one.
    with ThreadPoolExecutor(1) as reader, ThreadPoolExecutor(2) as writer:
        nxt, writes = reader.submit(load, todo[0][0]), []
        for i, (src, dst) in enumerate(todo):
            t0, cur = time.time(), nxt
            nxt = reader.submit(load, todo[i + 1][0]) if i + 1 < len(todo) else None
            try:
                mix = cur.result()
                if mix is None:
                    print(f"SKIPPED (too long): {src.name}", flush=True); continue
                out, rep = clean(mix, m, a.language, manual_spans(src.name), a.also)
                writes.append((src, writer.submit(encode, out, src, dst) if out is not None
                               else writer.submit(copy, src, dst)))
                while len(writes) > 2: finish(writes.pop(0))
                rep = dict(song=src.name, total_seconds=round(time.time() - t0, 1), **rep)
                with open(a.out / "report.jsonl", "a") as fh:
                    fh.write(json.dumps(rep, ensure_ascii=False, default=float) + "\n")
                print(f"{i + 1}/{len(todo)} [{rep['language']}] {rep['muted_spans']} muted, "
                      f"{rep['found_in_last_check']} left, {rep['total_seconds']}s: {src.name}", flush=True)
                torch.cuda.empty_cache()
                if nxt and torch.cuda.mem_get_info()[0] < 1.1 * 2**30:   # nearly full: restart before it fails
                    for w in writes: finish(w)
                    print("restart planned: graphics memory nearly full", flush=True)
                    sys.stdout.flush(); os._exit(75)
            except Exception as ex:
                traceback.print_exc(); print(f"FAILED {src.name}: {ex!r}", flush=True)
                fails[src.name] = fails.get(src.name, 0) + 1
                failfile.write_text(json.dumps(fails, ensure_ascii=False))
                if isinstance(ex, RuntimeError):   # GPU trouble poisons later songs: start fresh
                    for w in writes: finish(w)
                    print("RESTART needed after GPU error", flush=True)
                    sys.stdout.flush(); os._exit(75)
        for w in writes: finish(w)
    print(f"DONE in {time.time() - start:.0f}s", flush=True)


def copy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.stem + ".part.mp3")
    shutil.copyfile(src, tmp); tmp.replace(dst)


def finish(w):
    try: w[1].result()
    except Exception as ex: print(f"FAILED to write {w[0].name}: {ex!r}", flush=True)


if __name__ == "__main__":
    main()
