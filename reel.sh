#!/bin/bash
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"
[ -d .venv ] && source .venv/bin/activate
export PATH="/opt/homebrew/opt/ffmpeg-full/bin:$PATH"

VIDEO=""; MODE="accurate"; STYLE="pop"; COLOR="&H0000FFFF&"
FONT="Tamil Sangam MN"; LANGSET=""; TAMIL=0; BURN=0; FORCE=0

while [ $# -gt 0 ]; do
  case "$1" in
    --mode)  MODE="$2"; shift 2;;
    --style) STYLE="$2"; shift 2;;
    --color) COLOR="$2"; shift 2;;
    --font)  FONT="$2"; shift 2;;
    --lang)  LANGSET="$2"; shift 2;;
    --tamil) TAMIL=1; shift;;
    --burn)  BURN=1; shift;;
    --force) FORCE=1; shift;;
    *) VIDEO="$1"; shift;;
  esac
done

[ -z "$VIDEO" ] && { echo "Usage: ./reel.sh video.mov [--style pop|fill] [--color &H0000FFFF&] [--mode fast] [--lang ta] [--tamil] [--burn] [--force]"; exit 1; }
[ -f "$VIDEO" ] || { echo "File not found: $VIDEO"; exit 1; }
VIDEO="$(cd "$(dirname "$VIDEO")" && pwd)/$(basename "$VIDEO")"
BASE="${VIDEO%.*}"

FILTERS="$(ffmpeg -filters 2>/dev/null || true)"
echo "$FILTERS" | grep -qw ass || { echo "ffmpeg has no 'ass' filter. Run: brew install ffmpeg-full"; exit 1; }

if [ ! -f "$BASE.json" ] || [ "$FORCE" = 1 ]; then
  echo "==> [1/4] Transcribing (Tamil + English)"
  if [ -n "$LANGSET" ]; then
    python3 transcribe.py "$VIDEO" --mode "$MODE" --lang "$LANGSET"
  else
    python3 transcribe.py "$VIDEO" --mode "$MODE"
  fi
else
  echo "==> [1/4] Transcript exists, skipping (use --force to redo)"
fi

echo "==> [2/4] Tanglish SRT"
python3 tanglish_srt.py "$BASE.srt"

if [ "$BURN" = 1 ]; then RENDER="burn"; else RENDER="overlay"; fi

echo "==> [3/4] Tanglish word-highlight caption ($STYLE, $RENDER)"
python3 word_captions.py "$VIDEO" --tanglish --style "$STYLE" --color "$COLOR" --font "$FONT" --render "$RENDER"

if [ "$TAMIL" = 1 ]; then
  echo "==> [4/4] Tamil-script word-highlight caption"
  python3 word_captions.py "$VIDEO" --style "$STYLE" --color "$COLOR" --font "$FONT" --render "$RENDER"
fi

echo
echo "Done. Files next to the video:"
ls -1 "$BASE".srt "$BASE".tanglish.srt "$BASE".tanglish.ass "$BASE".tanglish.overlay.mov "$BASE".tanglish.captioned.mp4 2>/dev/null || true
