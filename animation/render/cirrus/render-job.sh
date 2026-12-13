#!/usr/bin/env bash
# Renders a storyboard at full size in one Armada job on cirrus. The job holds
# no storage key: job.py signs one URL per object, valid for a limited time.
# SHOTS lists the storyboard's shots: those already in the scene cache come
# with a download URL, the rest with an upload URL. Each new shot is uploaded
# as soon as it is rendered, so an evicted job loses only the shots in progress.
# Progress: rclone cat mirror:ca-wolves-film/films/<storyboard>/<ref>/render.log
set -euo pipefail
: "${REPO:=https://github.com/SchmidtDSE/ca-wolves}" "${REF:?}" "${STORYBOARD:?}" "${WORKERS:=16}"
: "${FILM_URL:?}" "${LOG_URL:?}" "${SHOTS:?}"
OUT=/work/out
mkdir -p "$OUT/frames"
exec > >(tee -a /work/render.log) 2>&1
upload_log() { curl -fsS -T /work/render.log "$LOG_URL" || true; }
trap upload_log EXIT

echo "node $NODE_NAME, $(grep -m1 'model name' /proc/cpuinfo), $(nproc --all) cores"
apt-get update -qq && apt-get install -y -qq ffmpeg git curl > /dev/null
# The image has the browsers but not the Python package; pin it to the image version.
pip install -q --break-system-packages playwright==1.66.0 pillow
git clone -q "$REPO" /work/repo && git -C /work/repo checkout -q "$REF"
echo "repo $REF"

mkdir -p /work/cache
python3 - <<'PY'
import json, os, subprocess
for s in json.loads(os.environ["SHOTS"]):
    if "get" in s:
        subprocess.run(f'curl -fsS "{s["get"]}" | tar -x -C /work/cache', shell=True, check=True)
        print(f"shot {s['key']}: downloaded", flush=True)
PY

# The signed log URL can be reused until it expires, so the log is re-uploaded
# every 5 minutes and progress can be read from the bucket while the job runs.
( while sleep 300; do upload_log; done ) &

python3 -m http.server 8767 --bind 127.0.0.1 -d /work/repo/animation > /dev/null 2>&1 &
sleep 2
FFMPEG=$(command -v ffmpeg) python3 /work/repo/animation/render/record.py \
  "/work/repo/animation/$STORYBOARD" "$OUT" --workers "$WORKERS" --dedicated \
  --cache /work/cache --on-shot "python3 /work/repo/animation/render/cirrus/upload_shot.py {}"

curl -fsS -T "$OUT/film.mp4" "$FILM_URL"
echo "uploaded film.mp4"
