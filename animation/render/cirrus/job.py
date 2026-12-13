#!/usr/bin/env python3
"""Write the Armada job file for a full-size film render on cirrus.

    python3 animation/render/cirrus/job.py REF [--storyboard storyboards/fire-season.json]
    armadactl -c cirrus submit animation/render/cirrus/<jobset>.yaml

REF is the ca-wolves commit to render. The job runs render-job.sh from that
commit in the Playwright image and writes to the RustFS bucket BUCKET under
films/<storyboard name>/<REF>/. It reads the bucket-scoped key from the Secret
ca-wolves-minio in armada-jobs.
"""
import argparse
from pathlib import Path

IMAGE = "mcr.microsoft.com/playwright/python:v1.66.0-noble"
ENDPOINT = "https://s3.carlboettiger.info"   # the cirrus RustFS
BUCKET = "ca-wolves-film"
SECRET = "ca-wolves-minio"
# 16 headless Chromium workers of about 3 GB each, and SwiftShader uses about
# two cores per worker.
WORKERS, CPU, MEM = 16, 32, "56Gi"

ap = argparse.ArgumentParser()
ap.add_argument("ref")
ap.add_argument("--storyboard", default="storyboards/fire-season.json")
a = ap.parse_args()
name = Path(a.storyboard).stem
jobset = f"film-{name}-{a.ref[:7]}"
prefix = f"films/{name}/{a.ref[:7]}"
boot = (f"apt-get update -qq && apt-get install -y -qq curl > /dev/null && "
        f"curl -fsSL https://raw.githubusercontent.com/SchmidtDSE/ca-wolves/{a.ref}/animation/render/cirrus/render-job.sh"
        f" -o /work/render-job.sh && exec bash /work/render-job.sh")
env = {"REF": a.ref, "STORYBOARD": a.storyboard, "WORKERS": WORKERS, "BUCKET": BUCKET, "PREFIX": prefix,
       "RCLONE_CONFIG_S3_TYPE": "s3", "RCLONE_CONFIG_S3_PROVIDER": "Other", "RCLONE_CONFIG_S3_ENV_AUTH": "true",
       "RCLONE_CONFIG_S3_ENDPOINT": ENDPOINT, "RCLONE_CONFIG_S3_NO_CHECK_BUCKET": "true"}
lines = [f'            - {{name: {k}, value: "{v}"}}' for k, v in env.items()]
lines.append("            - name: NODE_NAME\n              valueFrom: {fieldRef: {fieldPath: spec.nodeName}}")
for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
    lines.append(f"            - name: {k}\n              valueFrom: {{secretKeyRef: {{name: {SECRET}, key: {k}}}}}")
spec = f"""queue: cboettig
jobSetId: {jobset}
jobs:
  - namespace: armada-jobs
    priority: 1
    labels: {{app: ca-wolves-film}}
    podSpec:
      restartPolicy: Never
      priorityClassName: armada-default
      nodeSelector: {{kubernetes.io/arch: amd64}}
      containers:
        - name: render
          image: {IMAGE}
          command: ["bash", "-c", {boot!r}]
          env:
{chr(10).join(lines)}
          resources:
            requests: {{cpu: "{CPU}", memory: "{MEM}"}}
            limits:   {{cpu: "{CPU}", memory: "{MEM}"}}
          volumeMounts:
            - {{name: work, mountPath: /work}}
            - {{name: shm, mountPath: /dev/shm}}
      volumes:
        - {{name: work, emptyDir: {{sizeLimit: 20Gi}}}}
        - {{name: shm, emptyDir: {{medium: Memory, sizeLimit: 4Gi}}}}
"""
out = Path(__file__).parent / f"{jobset}.yaml"
out.write_text(spec)
print(f"{out}\nresults: {ENDPOINT}/{BUCKET}/{prefix}/film.mp4")
