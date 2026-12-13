#!/usr/bin/env bash
# Renders a storyboard at full size in one Armada job on cirrus and uploads the
# frames, the log and film.mp4 to RustFS. Armada restarts an evicted job from
# the beginning, so frames are copied to the bucket every few minutes and a
# restarted job fetches them and renders only the rest (record.py --resume).
set -euo pipefail
: "${REPO:=https://github.com/SchmidtDSE/ca-wolves}" "${REF:?}" "${STORYBOARD:?}" "${WORKERS:=16}"
: "${BUCKET:?}" "${PREFIX:?}"
DEST="s3:$BUCKET/$PREFIX"
OUT=/work/out
mkdir -p "$OUT/frames"
exec > >(tee -a /work/render.log) 2>&1
upload_log() { rclone copyto /work/render.log "$DEST/render-$(date -u +%Y%m%dT%H%M%S).log" || true; }
trap upload_log EXIT

echo "node $NODE_NAME, $(grep -m1 'model name' /proc/cpuinfo), $(nproc --all) cores"
apt-get update -qq && apt-get install -y -qq ffmpeg rclone git > /dev/null
git clone -q "$REPO" /work/repo && git -C /work/repo checkout -q "$REF"
echo "repo $REF"

rclone copy "$DEST/frames" "$OUT/frames" || true
echo "$(ls "$OUT/frames" | wc -l) frames from an earlier run"
( while sleep 300; do rclone copy "$OUT/frames" "$DEST/frames" --transfers 16 || true; done ) &
SYNC=$!

python3 -m http.server 8767 --bind 127.0.0.1 -d /work/repo/animation > /dev/null 2>&1 &
sleep 2
FFMPEG=$(command -v ffmpeg) python3 /work/repo/animation/render/record.py \
  "/work/repo/animation/$STORYBOARD" "$OUT" --workers "$WORKERS" --resume --dedicated

kill "$SYNC" || true
rclone copy "$OUT/frames" "$DEST/frames" --transfers 16
rclone copyto "$OUT/film.mp4" "$DEST/film.mp4"
echo "uploaded $DEST/film.mp4"
