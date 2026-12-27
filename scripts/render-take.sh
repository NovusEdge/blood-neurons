#!/bin/sh
# Render a take's map frames and encode them as a video. Runs inside the sandbox.
#   render-take.sh TAKE OUT.mp4 [nx-native options, e.g. --pack DIR]
set -eu
cd "$(dirname "$0")/.."
take="$1"
out="$2"
shift 2
sh scripts/native-build.sh nx.native.main out/native/nx-native
mkdir -p out
frames=$(mktemp -d "$PWD/out/frames.XXXXXX")
trap 'rm -rf "$frames"' EXIT
out/native/nx-native --take "$take" --out "$frames" "$@" 2>"$frames/log" || { cat "$frames/log" >&2; exit 1; }
cat "$frames/log" >&2
# The frame size is the take's after clamping, which the player prints.
size=$(sed -n 's/^take: .* frames at //p' "$frames/log")
fps=$(jq .fps "$take")
# A video is shared on its own, so it ends on four black seconds that credit its sources.
ends=$(jq '.frames / .fps' "$take")
cat >"$frames/credits.txt" <<'EOF'
Neuron catalog: bubskee, Apache-2.0
neuron-explorer caches: lyramakesmusic, MIT
Model and tokenizer: Qwen, Alibaba Cloud, Apache-2.0
Made with Blood: Anomaly, MIT
EOF
cat "$frames"/f*.rgba | ffmpeg -loglevel error -y -framerate "$fps" -f rawvideo -pixel_format rgba \
  -video_size "$size" -i - \
  -vf "tpad=stop_duration=4,drawtext=textfile=$frames/credits.txt:fontcolor=white:fontsize=h/30:line_spacing=12:x=(w-text_w)/2:y=(h-text_h)/2:enable='gte(t,$ends)'" \
  -c:v libx264 -pix_fmt yuv420p -crf 18 "$frames/video.mp4"
# Copied into place whole: an mp4 needs seeking, which the /data volume cannot do, and it will
# not overwrite a file either.
mkdir -p "$(dirname "$out")"
rm -f "$out"
cp "$frames/video.mp4" "$out"
