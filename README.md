<p align="center">
  <img src=".github/banner.svg" alt="MuteForge: the voice goes silent at a swear word while the music keeps playing" width="100%">
</p>

<p align="center">
  <b>Mutes swear words in your songs without stopping the music.</b><br>
  No bleeps, no holes. Only the voice fades out for a moment.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Linux-ffb454?logo=linux&logoColor=black" alt="Linux">
  <img src="https://img.shields.io/badge/NVIDIA_GPU-76b900?logo=nvidia&logoColor=white" alt="NVIDIA GPU">
  <img src="https://img.shields.io/badge/runs_on-your_computer-5ad1c8" alt="Runs on your computer">
</p>

<p align="center">
  <a href="#get-started">Get started</a> ·
  <a href="#see-it-run">See it run</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#questions">Questions</a>
</p>

## Why it sounds better

| | What you hear at a swear word |
|---|---|
| Bleep | A loud beep over the song |
| Muting the whole song | A hole in the beat |
| **MuteForge** | **The beat and melody, just without the voice** |

## Get started

```bash
git clone https://github.com/g1nt0n1x/MuteForge.git
cd MuteForge
bash install.sh                    # once, downloads everything it needs
bash clean.sh "/path/to/songs"     # a folder of MP3s, or a single MP3
```

The clean copies go into a `Clean` folder next to your songs. **Your originals are never changed.**

> [!NOTE]
> You need Linux, an NVIDIA graphics card (made on one with 8 GB) and about 12 GB of free space.

## Need the songs first?

`download/download.sh` turns a list of YouTube links into MP3s. It needs `yt-dlp`, `ffmpeg` and `node`.

Put the links into a text file, one per line, then run:

```bash
bash download/download.sh songs.txt "$HOME/Music/My Songs"
bash clean.sh "$HOME/Music/My Songs"
```

Run it again any time: songs it already downloaded are skipped. Only download music you are allowed to.

## See it run

A real run with three German songs (file names shortened):

```
1/3 [de] 0 muted, 0 left,  5.0s: Ausreden.mp3
2/3 [de] 5 muted, 0 left,  8.7s: BAD BIH.mp3
3/3 [de] 1 muted, 0 left,  9.7s: Eisblock.mp3
Comparing with online lyrics...
Lyrics: 3 songs compared, 1 to redo
1/1 [de] 2 muted, 0 left, 12.5s: Eisblock.mp3
```

In "Eisblock", the online lyrics showed a swear word that Whisper had misheard, so the song was fixed automatically. `0 left` means the final check heard no more swear words.

## How it works

| Step | What happens |
|---|---|
| ✂️ **Split** | AI separates the voice from the music. |
| 👂 **Listen** | Whisper writes down every word and when it is sung. |
| 🔇 **Mute** | The voice fades out at each swear word, and at exact copies of it in the chorus. |
| ✅ **Check** | It listens again, compares with the online lyrics and fixes what it missed. |

## What to expect

- **Languages:** English 🇬🇧, German 🇩🇪, Turkish 🇹🇷 and Albanian 🇦🇱. It misses more in Albanian, because Whisper understands it less well.
- **Speed:** 10 to 20 seconds per song on an RTX 3070 Ti Laptop.
- **Tried on:** 281 German and US rap songs, with about 1,500 mutes.
- **Private:** your music stays on your computer. Only the artist and title are sent to [LRCLIB](https://lrclib.net), to find the lyrics.

> [!IMPORTANT]
> It isn't perfect. Listen first before you play a song for children.

## Questions

<details>
<summary><b>It missed a word. What now?</b></summary>

If the song has its YouTube ID in the file name, like `Song [abcDEF12345].mp3`, create a file called `manual.json` in this folder with the start and end in seconds. Then delete the clean copy and run `clean.sh` again.

```json
{"abcDEF12345": [[61.2, 61.7]]}
```
</details>

<details>
<summary><b>Can I add my own words?</b></summary>

Yes, in the lists at the top of `src/muteforge.py`.
</details>

<details>
<summary><b>Can I stop it halfway?</b></summary>

Yes. Run the same command again and it skips the finished songs.
</details>

<details>
<summary><b>Why was a song skipped?</b></summary>

Songs over 15 minutes are left out.
</details>

<details>
<summary><b>Why does it miss words in songs with two languages?</b></summary>

It picks one main language per song. For Albanian mixed with another language, let it listen in Albanian as well:

```bash
ALSO=sq bash clean.sh "/path/to/songs"
```
</details>

<details>
<summary><b>How do I remove it?</b></summary>

Delete the `MuteForge` folder. Whisper is stored separately in `~/.cache/huggingface`, so delete it there too if nothing else uses it.
</details>

---

Built with [WhisperForge](https://github.com/g1nt0n1x/whisperforge), [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [Demucs](https://github.com/facebookresearch/demucs), BS-Roformer and [audio-separator](https://github.com/nomadkaraoke/python-audio-separator).
