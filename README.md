# Cutline

**Find a moment by what someone said. Turn it into a captioned clip on your own computer.**

A creator remembers the moment a guest explained a breakthrough, but the recording runs for twenty minutes and the guest used different words. Cutline lets the creator search by meaning, jump to the original audio, check the transcript and export a cut. The recording stays on the local machine.

![Cutline editor showing an Apollo 11 clip, transcript and timeline](docs/screen.png)

[Run locally](#run-locally) · [Try the demo](#try-the-demo) · [How it works](#how-it-works) · [Check the results](#check-the-results) · [Model and media credits](#model-and-media-credits)

## Run locally

Cutline targets **Python 3.12 on Windows x64** with an AVX2-capable CPU. Install [FFmpeg](https://ffmpeg.org/download.html) and ensure both `ffmpeg` and `ffprobe` are on your PATH. Use a build with libass, libx264 and AAC. Development checks used FFmpeg 8.0. The application uses local CPU inference without a GPU, account, API key or paid inference service.

**Windows shortcuts.** Run `SETUP.cmd` for the initial installation and `START.cmd` to launch. Open [127.0.0.1:8766](http://127.0.0.1:8766/) in a browser that supports H.264/AAC playback. Keep the server running while editing. Press Ctrl+C in its terminal to stop it.

**Manual setup.** From the project root in PowerShell, run each command after the preceding step succeeds. A clean installation needs internet access for the Python packages and about 171 MB of public model files. The model installer checks pinned sizes and SHA-256 digests.

```powershell
ffmpeg -version
ffprobe -version
py -3.12 -m venv .venv
$env:CUTLINE_IGNORE_LOCAL_WHEELS = "1"
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe engine/bootstrap.py
.\.venv\Scripts\python.exe engine/bootstrap.py --check
.\.venv\Scripts\python.exe app.py
```

For subsequent sessions use `START.cmd` or the last command above. Retain `.models/` and the environment for offline editing. On an existing development checkout, `CUTLINE_IGNORE_LOCAL_WHEELS=1` makes the engine use the installed environment instead of any optional `.deps/` overlay.

## Try the demo

1. Open the bundled **Apollo 11** project. The demo loads an earlier analysis of the included MP4 so you can explore the editor immediately.
2. In **Search by meaning**, enter **moon landing**. In the bundled transcript, the top result starts at **01:54.86** and contains the words “the Eagle has landed.” Select **Show raw ASR** to compare the untouched recognition result with [NASA transcript](https://www.nasa.gov/wp-content/uploads/static/history/alsj/a11/a11.landing.html) corrections supplied for the top demo clip (105.2 to 137.41 seconds). Those edits affect preview and export only. Listen to the neighboring words. Radio interference makes several of them wrong, which is a useful reason to review captions before publishing.
3. Clear the search, select a highlight and open **Why this clip?** to inspect the ranking signals. Drag the timeline edges or type **In** and **Out** in seconds. Choose **Edit words**, correct a word and replay the surrounding phrase to verify timing.
4. Preview **9:16 · Vertical** with the moving **Signal** highlight or the high-contrast **Paper** captions. Check that important visual content stays inside the crop.
5. Choose **Export clip** and download a captioned MP4 or an editable SRT file. The first subtitle starts relative to the exported clip, even when the scene starts minutes into the original video.
6. To run fresh inference, choose **Import video** and select an English-language recording you have permission to process. You can also import `media/demo.mp4` again. When finished, open the project menu at the top left and delete the imported project from your local library.

## How it works

| Stage | Implementation | Decision the user can inspect |
| --- | --- | --- |
| Import | FastAPI queues local work. FFprobe checks the streams. FFmpeg keeps compatible tracks and converts others to a playable MP4. | The editor shows the normalized source, duration and peaks from the first audio track. |
| Speech recognition | Faster Whisper runs the English `base.en` model on CPU with 8-bit computation. A voice detector skips quiet sections. | Each recognized word has a source timestamp and model confidence. A vocabulary hint can help with names. |
| Retrieval | MiniLM produces a 384-dimensional vector per transcript phrase. A local ONNX session encodes the query and ranks phrases by cosine similarity. | Search results link to recorded speech, including possible paraphrases. Listen before relying on a match. |
| Clip selection | The ranker evaluates contiguous phrases for relevance, coherence, pace, boundaries, length, opening and completeness. It discounts low-confidence speech. | A diversity penalty discourages repeated topics, and selected suggestions cannot share transcript spans. The displayed score represents editorial preferences. |
| Editing | The browser previews a time range and sends word corrections by index. Rendering uses a copy of the stored transcript. | An edit changes the exported captions. It leaves the source audio and saved machine transcript intact. |
| Export | FFmpeg trims, center crops and encodes H.264/AAC. libass draws the captions. A separate SRT export uses the same phrase boundaries. | The backend checks output dimensions and duration before offering the file. |

The ranker targets about 30 seconds per candidate and returns up to five suggestions. Short or sparse recordings can produce fewer. The score has no validated relationship with views or engagement. The model analyzes speech. It cannot identify speakers, detect visual action or track a moving face.

### Where to read the code

- [app.py](app.py) implements the local HTTP interface, bounded analysis queue, progress reports, project library and download cleanup.
- [engine/inference.py](engine/inference.py) decodes audio, runs speech recognition and creates sentence embeddings.
- [engine/ranking.py](engine/ranking.py) enumerates candidate windows, computes seven score components and selects distinct highlights.
- [render.py](render.py) handles media inspection, waveform alignment, caption grouping, cropping and export.
- [Engine notes](engine/README.md) explain the weights, retrieval baseline, evaluation method and model revisions.

## Check the results

From the project root, after installation, run the following checks. The two test commands exercise different suites.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m unittest engine.test_engine -v
.\.venv\Scripts\python.exe -m engine.smoke
.\.venv\Scripts\python.exe -m engine.evaluate
```

**Observed during development**

| Check | Result | Scope |
| --- | --- | --- |
| API and rendering | 21 tests passed | Includes real FFmpeg exports, byte-range playback, crop and rotation checks, caption timing, corrupt uploads and project deletion. API fixtures isolate model inference. |
| Engine | 14 tests passed | Includes local model checks, semantic search, sparse speech, silent media and nonoverlapping clip selection. |
| Full CPU analysis | 207 words, 41 phrases, 4 highlights | One 154.486-second historical recording. The smoke test recomputes the transcript and compares it with the bundled analysis. |
| Export and reimport | A 12-second portrait export at 1080 × 1920 yielded 16 words and one highlight on reimport | A local HTTP test client used the actual models. The imported project was deleted after the check. |

The retrieval check uses ten manually chosen queries on this one recording. Both exact word overlap and MiniLM found the chosen moment first for **7 of 10** queries. Within the first three hits, overlap found **7 of 10** and MiniLM found **8 of 10**. For example, semantic retrieval found the landing announcement, while token matching did better on “forward movement.” These cases were selected after inspecting the recording. General search quality and creator time savings need separate evaluation on unseen material.

### Optional browser test

After installing the application, activate the Python environment. With Node.js 20 or newer, run the commands below in the project folder. The first two commands install the optional test tools. The last one starts a temporary local server with isolated storage, drives Chromium through search, correction, trimming, SRT and MP4 export, reimport, fresh inference and deletion, checks five viewport widths and then stops the server.

~~~sh
npm install --no-save --package-lock=false playwright@1.58.2
npx playwright install chromium
python tests/browser.py
~~~

## Operating limits and privacy

- **Import** accepts a video with an audio track, from one second to 20 minutes, up to 400 MiB and a longest edge of 4096 pixels. H.264/AAC MP4 is the simplest choice. Files that cannot be decoded, exceed the conversion size budget or contain no detectable speech can fail.
- **Export** accepts clips from 0.1 to 180 seconds. Presets are original, 1080 × 1920, 1080 × 1080 and 1920 × 1080. The original option rounds dimensions down to even pixels where needed. Preview fonts, line wrapping and codec rounding can differ slightly from the final render.
- **Review** matters most for names, fast or overlapping speech, noise and unusual timestamps. Caption timing follows the speech model. A correction keeps its original time span.
- **Storage** uses a private project directory under `.data/` for the normalized video, transcript and job status. Deleting a project removes its local files. Browser downloads remain wherever you saved them. Small batches of phrases and embeddings may stay in memory until eviction or shutdown. Keep recordings, application state and model files out of version control.
- **Deployment** is intended for one user and one process bound to loopback. The server checks the request host and browser origin. It has no multiuser login system. Do not expose it to a network or put it behind a public tunnel.
- **Recovery** for an interrupted analysis is to delete the incomplete project and import the recording again. For missing models, run `engine/bootstrap.py --check` and repeat setup if necessary. If exports fail, verify the required FFmpeg codecs and filters and check available disk space.

## Model and media credits

This portfolio project was built with AI coding assistance. It integrates pretrained models and a custom clip-ranking workflow. No new speech or embedding model was trained here.

- [Whisper](https://github.com/openai/whisper) and its [SYSTRAN base.en conversion](https://huggingface.co/Systran/faster-whisper-base.en) use the MIT license. [Faster Whisper](https://github.com/SYSTRAN/faster-whisper) provides the local runtime.
- [Sentence Transformers all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) uses Apache 2.0. Cutline loads a pinned quantized ONNX model. See [bootstrap.py](engine/bootstrap.py) for artifact sources and checksums.
- The interface includes [Manrope](web/fonts/Manrope-LICENSE.txt) and [IBM Plex Mono](web/fonts/Mono-LICENSE.txt) under the SIL Open Font License 1.1. The video renderer requests Arial Bold with system fallback. [FFmpeg](https://ffmpeg.org/legal.html) is installed independently.
- The Apollo 11 demo combines [landing radio audio](https://commons.wikimedia.org/wiki/File:Pouso_da_Apollo_11_na_Lua.ogg) with historical NASA photographs from Wikimedia Commons. The stills show [Eagle before docking](https://commons.wikimedia.org/wiki/File:Apollo_11_lunar_module.jpg) by Michael Collins, [Earth above the lunar horizon](https://commons.wikimedia.org/wiki/File:Earth_Rise_as_Seen_From_Lunar_Surface.jpg) and [Buzz Aldrin’s bootprint](https://commons.wikimedia.org/wiki/File:Apollo_11_bootprint_-_GPN-2001-000014.jpg). Each Commons record identifies the original NASA material as public domain in the United States. [The montage script](media/prepare.py) crops and animates the photographs over the radio recording. The images illustrate different moments in the mission. The soundtrack and photographs were recorded separately. NASA has no affiliation with this project.
