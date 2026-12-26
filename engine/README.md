# How Cutline finds a clip

Cutline analyzes English speech on the user's CPU. Both learned models run locally. The highlight ranker combines their output with explicit editing heuristics. Nobody trained a neural model to predict popularity here.

## Run and verify

Use a fresh Python 3.12 environment, run commands from the Cutline root and install FFmpeg for the web app. A one-time online setup fetches public dependencies and about 171 MB of model artifacts. Retain the `.models` folder for offline use. No account or API key is needed.

```sh
python -m pip install -r requirements.txt
python engine/bootstrap.py
python engine/bootstrap.py --check
python -m unittest engine.test_engine
python -m engine.smoke
python -m engine.evaluate
```

The engine alone only needs `engine/requirements.txt`. A local development checkout may have `.deps` containing selected wheels. Set `CUTLINE_IGNORE_LOCAL_WHEELS=1` when testing a clean installation. Do not commit model files, environments, third-party wheels, or user uploads. The launcher should use a single application process.

## Trace a suggestion from video to timeline

1. **Decode.** PyAV reads the first audio track from a local file handle, converts it to 16 kHz mono samples and bounds both container duration and decoded length to 90 minutes. The engine rejects empty, silent and undecodeable files. The web layer can apply tighter limits. A stream with gaps or unusual timestamps may need preprocessing before its captions align.
2. **Transcribe.** Faster Whisper runs Whisper base.en on CPU with 8-bit computation and a four-beam search. The bundled voice detector skips quiet stretches. The app can pass a short vocabulary hint. Each recognized word includes its start, end, text and estimated confidence. Times refer to the original media timeline. Word probabilities reflect the model's estimates and can be wrong.
3. **Find candidate boundaries.** The splitter uses punctuation, speech gaps and a soft 12-second maximum to cover recordings with sparse punctuation. A row sometimes represents a phrase instead of a grammatical sentence.
4. **Encode.** MiniLM transforms those rows into 384-dimensional vectors. Attention-masked mean pooling ignores padding, then each vector is normalized to length one. Searching for a phrase computes its vector and ranks rows by cosine similarity. The score measures direction similarity and has no probability interpretation. The top hit may still be irrelevant. Search retrieves existing speech without generating quotes.
5. **Rank.** Candidate clips span contiguous rows. Windows prefer the requested length, avoid long pauses and preserve utterances. The seven observable signals are topical similarity (17%), local semantic coherence (10%), speech pace (15%), clean boundaries (11%), duration fit (14%), opening cue (13%) and sentence completeness plus vocabulary variation (20%). The weighted score is multiplied by `0.78 + 0.22 × mean word confidence`. These are editorial preferences. They have not been validated against viewer retention.
6. **Diversify.** Select the best available window, exclude any that overlap it, then subtract 0.24 times the highest positive similarity to a previously chosen clip before choosing again. A lower displayed quality score can appear earlier if that clip brings a new topic. Titles come from existing clauses, with preference for concise statements and specific terms. Short or sparse recordings may yield fewer suggestions.
7. **Review.** The creator checks the source, edits captions and selects a cut. The engine does not publish content. Developers can call `suggest(analysis, target_seconds=30, limit=5)` to recompute suggestions without retranscribing.

## Recorded development checks

A clean Python 3.12 Windows environment installed the project requirements, passed `pip check` and used no local wheel overlay. The bootstrap fetched and checksum-verified six files into a separate empty folder. Fourteen engine tests passed, including model hashes, semantic retrieval, transcript integrity, nonoverlapping clips, silence, invalid input and short recordings. CTranslate2 4.6.0 can issue a Windows warning for deprecated `pkg_resources`. An explicit setuptools pin preserves compatibility.

On the bundled 154.486-second MP4, one CPU smoke run took 7.194 seconds after import. It produced 207 timestamped words, 41 phrase rows and four nonoverlapping highlights. The local result matched the bundled JSON. This timing excludes file upload, video normalization, waveform generation and export. It is a single observation on this computer. Other builds or processors can change timings and transcripts.

The recording has noisy historical radio. Searching for “moon landing” retrieved the phrase at 114.86 to 120.64 seconds containing “the Eagle has landed.” Other words in the same phrase are inaccurate. Review before quoting or posting. The demo transcript does not serve as an authoritative historical record.

`evaluate.py` checks whether a retrieved row includes a selected moment. The ten queries and times were chosen manually after inspecting this one demonstration. The baseline uses descending count of distinct shared English word tokens, with chronological tie breaking. The model uses cosine similarity only.

| Method | Target in first result | Target in first three |
| --- | ---: | ---: |
| Exact token overlap | 7/10 | 7/10 |
| MiniLM cosine search | 7/10 | 8/10 |

The exact overlap baseline found the selected “forward movement” and “the ground” moments that MiniLM missed. MiniLM found “moon landing” and “how much time is left” despite missing exact terms. Multiple moments can reasonably answer a query. These examples test the implementation and show tradeoffs. They do not establish general accuracy, transcription word error rate or usefulness to creators. A stronger study would freeze queries and acceptable time windows on unrelated recordings, compare methods blindly and measure creator edit time.

## Model provenance

- [SYSTRAN Faster Whisper base.en](https://huggingface.co/Systran/faster-whisper-base.en/tree/3d3d5dee26484f91867d81cb899cfcf72b96be6c), a CTranslate2 conversion of [OpenAI Whisper](https://github.com/openai/whisper), MIT.
- [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/1110a243fdf4706b3f48f1d95db1a4f5529b4d41), Sentence Transformers, Apache 2.0. Cutline selects the quantized AVX2 ONNX export for local x64 CPUs.
- [Faster Whisper](https://github.com/SYSTRAN/faster-whisper) provides the transcription runtime and its voice detector. [ONNX Runtime](https://github.com/microsoft/onnxruntime) executes the sentence model. `bootstrap.py` pins upstream revisions, byte counts and SHA-256 checksums. Preserve upstream notices if redistributing model weights.

## Limits worth discussing

No speaker identification, visual scene analysis, cloud inference or model fine-tuning is claimed. The ranker is designed around spoken English. Music, silent action, multilingual talks, proper names, heavy noise and rapid overlapping speech may give weak results. Vectors and small batches of source phrases stay in a bounded in-process cache until eviction or shutdown. The web application controls on-disk storage and deletion. Stop the application to clear the inference process memory.
