#!/usr/bin/env python3
"""Write the Armada job file for a full-size film render on cirrus.

    python3 animation/render/cirrus/job.py REF [--storyboard storyboards/fire-season.json]
    armadactl -c cirrus submit animation/render/cirrus/<jobset>.yaml

REF is the ca-wolves commit to render. The job runs render-job.sh from that
commit in the Playwright image. Its outputs go to the bucket ca-wolves-film on
the cirrus RustFS under films/<storyboard name>/<REF>/. The job holds no key:
this script signs one PUT URL per output with the rclone remote `mirror`
(~/.config/rclone/rclone.conf), valid for --hours. The URLs sit in the job file,
which is not committed.
"""
import argparse
from pathlib import Path

IMAGE = "mcr.microsoft.com/playwright/python:v1.66.0-noble"
ENDPOINT = "https://s3.carlboettiger.info"   # the cirrus RustFS
BUCKET = "ca-wolves-film"
REMOTE = "mirror"
# 16 headless Chromium workers of about 3 GB each, and SwiftShader uses about
# two cores per worker.
WORKERS, CPU, MEM = 16, 32, "56Gi"

ap = argparse.ArgumentParser()
ap.add_argument("ref")
ap.add_argument("--storyboard", default="storyboards/fire-season.json")
ap.add_argument("--hours", type=int, default=24, help="how long the upload URLs stay valid")
a = ap.parse_args()
name = Path(a.storyboard).stem
jobset = f"film-{name}-{a.ref[:7]}"
prefix = f"films/{name}/{a.ref[:7]}"
boot = (f"apt-get update -qq && apt-get install -y -qq curl > /dev/null && "
        f"curl -fsSL https://raw.githubusercontent.com/SchmidtDSE/ca-wolves/{a.ref}/animation/render/cirrus/render-job.sh"
        f" -o /work/render-job.sh && exec bash /work/render-job.sh")


def signer():
    """An S3 client with the credentials of the rclone remote, read in place."""
    import configparser
    import boto3
    from botocore.client import Config
    c = configparser.ConfigParser()
    c.read(Path.home() / ".config/rclone/rclone.conf")
    r = c[REMOTE]
    return boto3.client("s3", endpoint_url=ENDPOINT, region_name=r.get("region", "us-east-1"),
                        aws_access_key_id=r["access_key_id"], aws_secret_access_key=r["secret_access_key"],
                        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}))


s3 = signer()
put = lambda key: s3.generate_presigned_url("put_object", Params={"Bucket": BUCKET, "Key": f"{prefix}/{key}"},
                                            ExpiresIn=a.hours * 3600)
env = {"REF": a.ref, "STORYBOARD": a.storyboard, "WORKERS": WORKERS,
       "FILM_URL": put("film.mp4"), "LOG_URL": put("render.log"), "FRAMES_URL": put("frames.tar")}
lines = [f'            - {{name: {k}, value: "{v}"}}' for k, v in env.items()]
lines.append("            - name: NODE_NAME\n              valueFrom: {fieldRef: {fieldPath: spec.nodeName}}")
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
print(f"{out}\nresults: {REMOTE}:{BUCKET}/{prefix}/")
