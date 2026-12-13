#!/usr/bin/env bash
# Records the GLEN tutorial session on a GPU slice on cirrus and cuts a first
# film. The job holds no storage key: job.py signs the upload URLs.
# Progress: rclone cat mirror:ca-wolves-film/tutorial/<ref>/record.log
set -euo pipefail
: "${REPO:=https://github.com/SchmidtDSE/ca-wolves}" "${REF:?}" "${LOG_URL:?}" "${RUN_URL:?}" "${FILM_URL:?}"
exec > >(tee -a /work/record.log) 2>&1
upload_log() { curl -fsS -T /work/record.log "$LOG_URL" || true; }
trap upload_log EXIT
echo "node $NODE_NAME, $(grep -m1 'model name' /proc/cpuinfo), $(nproc --all) cores"
apt-get update -qq && apt-get install -y -qq ffmpeg git curl libvulkan1 libegl1 libgl1 vulkan-tools > /dev/null
pip install -q --break-system-packages playwright==1.66.0 pillow
git clone -q "$REPO" /work/repo && git -C /work/repo checkout -q "$REF"
echo "repo $REF"
nvidia-smi --query-gpu=name,memory.used,memory.total,utilization.gpu --format=csv || true
BEST=$(python3 /work/repo/animation/render/cirrus/gpu_probe.py | tee /dev/stderr | sed -n 's/^BEST //p')
if [ -n "$BEST" ]; then export RECORD_CHROME="$BEST"; else echo "no GPU renderer found; using SwiftShader"; fi
( while sleep 120; do upload_log; done ) &

T=/work/repo/animation/tutorial
python3 "$T/record_session.py" "$T/tutorial.json" /work/run
tar -cf /work/run.tar -C /work run
curl -fsS -T /work/run.tar "$RUN_URL"
echo "uploaded run.tar ($(du -h /work/run.tar | cut -f1))"
python3 "$T/compose.py" /work/run "$T/captions.json" /work/film.mp4
curl -fsS -T /work/film.mp4 "$FILM_URL"
echo "uploaded film.mp4"
