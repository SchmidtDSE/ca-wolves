#!/usr/bin/env python3
"""Render a storyboard of the wolf, migration and fire animation to video, one frame at a time.

Adapted from boettiger-lab/wyoming-public-demo animation/render/record.py. Shots
here can also set and fade the page's film state (window.anim.setState): the
projection, the H3 grid levels, the habitat map, the 30x30 overlay and the
statistics panel. In a shot, "set" fixes values from its first frame and "fade"
moves a numeric value from a to b, either over the whole shot ([a, b]) or
between two times in seconds within it ([a, b, t0, t1]). Values carry over from
one shot to the next.

The page (../index.html?capture=1) exposes window.anim. For every frame we set
the seasonal clock, the camera and the caption, wait until all tiles are loaded
and the frame is drawn, and save a screenshot. Frames depend only on their own
time and camera, so workers take short runs of frames from a shared queue.
Software WebGL (SwiftShader) is slow, but it changes only how long the render
takes, not what it looks like.

Usage:
    python3 render/record.py storyboards/fire-season.json OUT_DIR [--workers 2] [--preview]

Each worker is one headless Chromium of about 3 GB. In a shared JupyterHub pod
keep to the default of 2 workers; the script refuses to start workers that
would take more than half the container's free memory.

OUT_DIR gets frames/NNNNN.jpg and film.mp4. Keep it outside the repo. --preview
renders at half resolution (same framing) and 15 fps to check a storyboard quickly. Serve the
animation folder first, for example:
    python3 -m http.server 8767 -d animation
"""
import argparse
import asyncio
import json
import math
import os
import subprocess
import time
from pathlib import Path

from playwright.async_api import async_playwright

CHROME_ARGS = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
               "--ignore-gpu-blocklist"]
CAPTION_FADE = 0.7  # seconds
# Measured peak RSS of one headless Chromium with this page at a 1920x1080 viewport.
BROWSER_MB = int(os.environ.get("RECORD_BROWSER_MB", 3000))


def available_mb():
    """Free memory under this container's cgroup limit, or None if unknown."""
    try:
        cg = Path("/sys/fs/cgroup")
        limit = (cg / "memory.max").read_text().strip()
        if limit == "max":
            return None
        return (int(limit) - int((cg / "memory.current").read_text())) / 2**20
    except OSError:
        return None


def ease(u):
    """Smootherstep: zero velocity and acceleration at both ends."""
    u = min(max(u, 0.0), 1.0)
    return u * u * u * (u * (u * 6 - 15) + 10)


def lerp(a, b, u):
    return a + (b - a) * u


def mercator(lon, lat):
    return lon / 360 + 0.5, 0.5 - math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) / (2 * math.pi)


def unmercator(x, y):
    return (x - 0.5) * 360, math.degrees(2 * math.atan(math.exp((0.5 - y) * 2 * math.pi)) - math.pi / 2)


def camera_at(cams, u):
    """Camera along a list of keyframes, eased over the whole shot."""
    if len(cams) == 1:
        return cams[0]
    u = ease(u) * (len(cams) - 1)
    i = min(int(u), len(cams) - 2)
    a, b, w = cams[i], cams[i + 1], u - i
    ax, ay = mercator(*a["center"])
    bx, by = mercator(*b["center"])
    return {
        "center": list(unmercator(lerp(ax, bx, w), lerp(ay, by, w))),
        "zoom": lerp(a["zoom"], b["zoom"], w),
        "pitch": lerp(a.get("pitch", 0), b.get("pitch", 0), w),
        "bearing": lerp(a.get("bearing", 0), b.get("bearing", 0), w),
    }


def fade_at(f, secs, length):
    # A list of [a, b, t0, t1] segments plays them in turn.
    if isinstance(f[0], list):
        f = [g for g in f if g[2] <= secs][-1:] or f[:1]
        f = f[0]
    a, b = f[0], f[1]
    t0, t1 = (f[2], f[3]) if len(f) == 4 else (0, length)
    return round(lerp(a, b, ease((secs - t0) / max(t1 - t0, 1e-6))), 4)


def plan_frames(board, fps):
    """One dict per frame: clock day, camera, caption and its opacity, filter, film state."""
    frames = []
    state = dict(board.get("state", {}))
    for shot in board["shots"]:
        state.update(shot.get("set", {}))
        fades = shot.get("fade", {})
        n = round(shot["seconds"] * fps)
        c0, c1 = shot["clock"]
        cap = shot.get("caption")
        for k in range(n):
            u = k / max(n - 1, 1)
            secs = k / fps
            op = 0.0
            if cap:
                c_in, c_out = shot.get("caption_in", 0.5), shot.get("caption_out", shot["seconds"] - 0.5)
                op = min(1.0, max(0.0, (secs - c_in) / CAPTION_FADE), max(0.0, (c_out - secs) / CAPTION_FADE))
            frames.append({
                "t": lerp(c0, c1, u),
                "cam": camera_at(shot["camera"], u),
                "caption": cap or "",
                "op": round(op, 3),
                "filter": shot.get("filter"),
                "pinch": bool(shot.get("pinch")),
                "trail": shot.get("trail", board.get("trail", 7)),
                "wolfTrail": shot.get("wolf_trail", board.get("wolf_trail", 10)),
                "state": {**state, **{k: fade_at(f, secs, shot["seconds"]) for k, f in fades.items()}},
            })
        state.update({k: f[1] for k, f in fades.items()})
    return frames


CHUNK = 10   # frames a worker takes from the queue at a time


MAX_TRIES = 3  # attempts at a run of frames before a worker gives it up


async def open_page(p, wid, url, size, scale):
    browser = await p.chromium.launch(args=CHROME_ARGS)
    # The viewport is always the film's size, so the camera frames the same
    # area; a preview renders fewer pixels through the device scale factor.
    page = await browser.new_page(viewport={"width": size[0], "height": size[1]},
                                  device_scale_factor=scale)
    page.on("pageerror", lambda e: print(f"[w{wid}] pageerror: {e}"))
    # Software WebGL takes well over Playwright's 30 s default on steep terrain shots.
    page.set_default_timeout(600_000)
    await page.goto(url, wait_until="load")
    await page.evaluate("window.anim.ready")
    return browser, page


async def worker(wid, url, frames, queue, progress, out, size, scale):
    """Render runs of frames from the queue. A run that fails (a timed-out
    screenshot, a crashed browser) goes back on the queue, up to MAX_TRIES
    times, and the worker starts a fresh browser."""
    async with async_playwright() as p:
        browser = page = None
        while not queue.empty():
            run, tries = queue.get_nowait()
            try:
                if page is None:
                    browser, page = await open_page(p, wid, url, size, scale)
                    current_filter = "unset"
                for i in run:
                    f = frames[i]
                    path = out / f"{i:05d}.jpg"
                    if path.exists():
                        continue
                    if json.dumps(f["filter"]) != current_filter:
                        await page.evaluate("f => window.anim.setFilter(f || {species: ['E','M','P'], herds: null})", f["filter"])
                        current_filter = json.dumps(f["filter"])
                    await page.evaluate(
                        """f => { window.anim.setState(f.state); window.anim.setTrail(f.trail); window.anim.setWolfTrail(f.wolfTrail);
                                  window.anim.jumpTo(f.cam); window.anim.setTime(f.t); window.anim.setCaption(f.caption, f.op); }""", f)
                    await page.evaluate("window.anim.frameReady()")
                    await page.screenshot(path=str(path), type="jpeg", quality=93)
                    progress["done"] += 1
                    if progress["done"] % 50 == 0:
                        d, el = progress["done"], time.time() - progress["t0"]
                        print(f"{d}/{progress['n']} frames, {el / d:.1f} s per frame overall, "
                              f"about {(progress['n'] - d) * el / d / 60:.0f} min left", flush=True)
            except Exception as e:
                msg = str(e).splitlines()[0] if str(e) else type(e).__name__
                print(f"[w{wid}] frames {run[0]}-{run[-1]}, try {tries + 1}: {msg}", flush=True)
                if tries + 1 < MAX_TRIES:
                    queue.put_nowait((run, tries + 1))
                try:
                    await browser.close()
                except Exception:
                    pass
                browser = page = None
        if browser:
            await browser.close()


def encode(frames_dir, fps, out_mp4):
    ffmpeg = os.environ.get("FFMPEG")
    if not ffmpeg:
        import imageio_ffmpeg   # bundles an ffmpeg with libx264
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-framerate", str(fps),
                    "-i", str(frames_dir / "%05d.jpg"), "-c:v", "libx264", "-preset", "slow",
                    "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out_mp4)],
                   check=True)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("storyboard")
    ap.add_argument("out")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--base", default="http://localhost:8767/")
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--frames", help="render only these frame numbers, e.g. 135,400; no video")
    ap.add_argument("--resume", action="store_true", help="skip frames already in OUT_DIR/frames")
    ap.add_argument("--dedicated", action="store_true",
                    help="the container runs only this render, so workers may use all its free memory")
    args = ap.parse_args()

    board = json.loads(Path(args.storyboard).read_text())
    fps = board.get("fps", 30)
    size = (board.get("width", 1920), board.get("height", 1080))
    scale = 1.0
    if args.preview:
        fps, scale = 15, 0.5
    frames = plan_frames(board, fps)
    out = Path(args.out)
    (out / "frames").mkdir(parents=True, exist_ok=True)
    (out / "plan.json").write_text(json.dumps({"fps": fps, "size": size, "scale": scale,
                                               "frames": len(frames)}))
    url = args.base + board.get("query", "?capture=1")

    todo = [int(x) for x in args.frames.split(",")] if args.frames else list(range(len(frames)))
    if args.resume:
        todo = [i for i in todo if not (out / "frames" / f"{i:05d}.jpg").exists()]
    n = len(todo)
    w = max(1, min(args.workers, n))
    share = 1 if args.dedicated else 2
    # The pod's memory is shared with other sessions, and an out-of-memory kill
    # takes all of them down. Use at most half of what is free.
    free = available_mb()
    if n and free is not None and w * BROWSER_MB > free / share:
        raise SystemExit(f"{w} workers need about {w * BROWSER_MB} MB; only {free:.0f} MB is free "
                         f"in this container. Use --workers {max(1, int(free / share // BROWSER_MB))} "
                         "or render on a cluster.")
    # Workers take short runs of consecutive frames from one queue, so a worker
    # on slow frames does not hold up the end while the others sit idle.
    queue = asyncio.Queue()
    for k in range(0, n, CHUNK):
        queue.put_nowait((todo[k:k + CHUNK], 0))
    progress = {"done": 0, "n": n, "t0": time.time()}
    print(f"{n} of {len(frames)} frames at {fps} fps, {round(size[0] * scale)}x{round(size[1] * scale)}, {w} workers")
    t0 = time.time()
    if n:
        await asyncio.gather(*[worker(i, url, frames, queue, progress, out / "frames", size, scale)
                               for i in range(w)])
    print(f"rendered in {time.time() - t0:.0f} s")
    missing = [i for i in todo if not (out / "frames" / f"{i:05d}.jpg").exists()]
    if missing:
        raise SystemExit(f"{len(missing)} frames failed {MAX_TRIES} times, first {missing[:10]}")
    if args.frames:
        return
    encode(out / "frames", fps, out / "film.mp4")
    print(f"wrote {out / 'film.mp4'}")


if __name__ == "__main__":
    asyncio.run(main())
