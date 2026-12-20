# Caption Studio

Create **Tamil, Tanglish and English captions** on an Apple Silicon Mac. Transcribe a recording, adjust individual words directly on the video and export a captioned MP4 or editable subtitles.

**[Download ZIP](https://github.com/Yuvaraj-0/caption-studio/archive/refs/heads/main.zip)** · [Quick start](#quick-start) · [Edit your first video](#edit-your-first-video) · [Troubleshooting](#troubleshooting)

![Caption Studio with the Tanglish word “idea” selected and its font, weight, size and position controls visible](docs/editor.jpg)

## Quick start

Use a **Mac with an Apple Silicon chip** and [Homebrew](https://brew.sh/). Open Terminal and run `brew --version` to check that Homebrew is ready. Allow several gigabytes of free space for dependencies, speech models and rendered video. The first installation needs an internet connection.

### Option 1 — Download without Git

1. [Download Caption Studio as a ZIP](https://github.com/Yuvaraj-0/caption-studio/archive/refs/heads/main.zip) and double-click the ZIP to extract it.
2. If you extracted it in Downloads, paste these commands into Terminal.

```bash
cd ~/Downloads/caption-studio-main
bash setup.sh && bash start.sh
```

If you saved the folder elsewhere, type `cd ` with a trailing space, drag the extracted folder into Terminal and press Return. Then run `bash setup.sh && bash start.sh`.

### Option 2 — Clone with Git

```bash
git clone https://github.com/Yuvaraj-0/caption-studio.git
cd caption-studio
bash setup.sh && bash start.sh
```

### Open the editor

Once Terminal says **Caption Studio is ready**, open **[http://127.0.0.1:3000](http://127.0.0.1:3000)**. Keep Terminal open while editing. Press **Control+C** to stop both servers.

For later sessions, open Terminal in the project folder and run just one command.

```bash
bash start.sh
```

The installer prepares a Python virtual environment, Node.js, FFmpeg with libass, libsndfile, the Next.js frontend and Chromium for rendering. It installs missing system packages through Homebrew. The default model download is about **2.1 GiB**. The local engines work without an API key.

## Edit your first video

1. Drop an MP4, MOV, M4V, MKV or WebM file into the editor. Choose the **spoken language** and click **Generate captions**.
2. Pick a track above the preview. Review the transcript, adjust timing or split a long caption. Check names, numbers and mixed-language phrases.
3. Open **Styles** and choose from 45 presets, including 10 animated styles. Choose **Video** to style the whole active track or **Range** or **Cue** to style a smaller section.
4. Pause and click a word on the video. Change its text, font, weight or size, then drag it into place. Use **Styles → Edit word** to select by number when a word repeats.
5. Wait for **Saved**, then choose **Export**. Back up the project JSON alongside the original video to keep editing later.

**Tip** — Apply a full-video preset before adjusting individual words. Applying a preset to the entire video replaces individual styling on that language track. **Undo** restores the previous design.

### Speech and translation

| Choose | Default model | First track |
| --- | --- | --- |
| Tamil | Kili | தமிழ் |
| Tanglish · Tamil + English | Kili | Tamil in Latin letters with English words |
| English | Parakeet TDT v2 | English |
| Detect automatically | Whisper Turbo, installed separately | Detected language |

Automatic word sync is enabled for Kili and Parakeet. Unclear passages can keep phrase timing. Translations also use phrase timing because words can change order. M2M100 provides editable Tamil–English translation suggestions.

### Export formats

| Output | Best for |
| --- | --- |
| Captioned MP4 | Sharing a finished video with animation and word styling |
| Alpha MOV or Matte MOV | Compositing captions in a video editor |
| SRT or WebVTT | Timed text without visual styling |
| ASS or FCPXML | Simplified subtitle effects or editable titles in DaVinci Resolve |
| Project JSON | Continuing work with the original video and fonts |

## Smaller installations

Use one of these **instead of** the default setup command to save download space. Run `bash start.sh` after setup.

| What you need | Command |
| --- | --- |
| Tamil and Tanglish speech only | `bash setup.sh tamil` |
| English speech only | `bash setup.sh english` |
| Editor and renderer without speech models | `bash setup.sh --no-models` |

To add an engine later, run its command from the project folder.

```bash
.venv/bin/python -m scripts.install_kili
.venv/bin/python -m scripts.install_english
.venv/bin/python -m scripts.install_translation
```

For optional automatic language detection, run `.venv/bin/hf download mlx-community/whisper-large-v3-turbo`. Restart the app after adding models.

## Troubleshooting

| Problem | What to do |
| --- | --- |
| `brew: command not found` | Install [Homebrew](https://brew.sh/), follow its shell setup instructions and reopen Terminal. |
| `No such file or directory` for setup.sh | Run `pwd` and `ls`. Change into the folder containing `setup.sh` and `start.sh`. |
| Port 3000 or 8000 is in use | Stop the earlier server in its Terminal window with Control+C, then run `bash start.sh` again. |
| Generate captions is disabled | Select a video and check [engine readiness](http://127.0.0.1:3000/api/engines). Install the matching model and reload the page. |
| A model download stopped | Check free space and rerun that model's install command. The installers verify file checksums. |
| Video export cannot find Chromium | Run `frontend/node_modules/.bin/playwright-core install chromium --only-shell` from the project folder. |

## Local storage and privacy

The app runs on the local machine. Keep ports 3000 and 8000 on loopback. The editor is designed for one user and has no sign-in system.

- `data/` contains uploads, projects, job history, custom fonts and renders. Set `CAPTION_DATA_DIR` to use another location.
- `.models/` contains the downloaded ONNX models. The Git repository excludes this folder and `data/`.
- Local recognition and translation use local files. The optional Sarvam adapter sends audio to a cloud provider only when explicitly configured and selected with consent.

## Development and tests

The frontend uses Next.js and React. FastAPI handles projects, speech jobs and FFmpeg exports. Preview and video export share the [caption renderer](frontend/src/lib/paint.js).

After setup, run these checks from the project folder.

```bash
.venv/bin/python -m pip install -r requirements-test.txt
CAPTION_RENDER_TESTS=1 .venv/bin/python -m unittest discover -s tests -v
node frontend/check-animations.mjs
```

For frontend development, stop the production servers and run each service in its own Terminal tab from the repository root.

```bash
.venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

```bash
cd frontend
npm run dev -- -H 127.0.0.1
```

## Credits

- [Kili](https://huggingface.co/shrirajh/parakeet-tamil-kili) by shrirajh for Tamil and mixed speech.
- [NVIDIA Parakeet TDT v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) via [istupakov's ONNX conversion](https://huggingface.co/istupakov/parakeet-tdt-0.6b-v2-onnx) for English.
- [M2M100 418M](https://huggingface.co/Xenova/m2m100_418M) for local translation.
- [Bundled fonts and license notices](frontend/public/fonts/) and the [font manifest](shared/fonts.json).

Model weights are downloaded separately. Review each model's terms before using it in your project.
