#!/usr/bin/env python3
"""Record a live session in a GLEN app, following a tutorial script.

    python3 animation/tutorial/record_session.py animation/tutorial/tutorial.json OUT

The browser drives the real app: it clicks the panel, turns layers on, moves
sliders, zooms with the mouse wheel and types questions to the chat agent, whose
answers come live from the app's LLM and MCP server. Chrome's screencast saves
each painted frame with its time (OUT/frames/*.jpg, OUT/frames.json), and the
script logs a mark at each named step and at the start and end of every agent
answer (OUT/events.json). compose.py then cuts the film from these: it speeds
up the time the agent spends working and adds the captions.

The page is not changed except for a drawn mouse pointer, since a headless
browser shows none. The recorder reads the map's zoom and projects coordinates
to pixels through MapLibre, which an init script finds when the app adds its
first control; every camera move is still a mouse wheel or click.

A GPU node passes its browser flags in RECORD_CHROME, as for record.py.
"""
import asyncio
import base64
import json
import math
import os
import sys
import time
from pathlib import Path

from playwright.async_api import async_playwright

CHROME_ARGS = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
               "--ignore-gpu-blocklist"]
CHROME = json.loads(os.environ.get("RECORD_CHROME") or "{}")
AGENT_TIMEOUT = 900  # seconds for one answer
QUALITY = int(os.environ.get("SCREENCAST_QUALITY", 90))

INIT_JS = r"""
(() => {
  // Find the MapLibre map when the app adds its first control.
  const hook = (lib) => {
    const add = lib.Map.prototype.addControl;
    lib.Map.prototype.addControl = function (...a) { window.__demoMap = window.__demoMap || this; return add.apply(this, a); };
  };
  let lib;
  Object.defineProperty(window, 'maplibregl', {
    configurable: true,
    get() { return lib; },
    set(v) { lib = v; try { hook(v); } catch (e) {} },
  });
  // A drawn pointer, since headless Chrome shows none.
  const draw = () => {
    if (document.getElementById('demo-cursor')) return;
    const c = document.createElement('div');
    c.id = 'demo-cursor';
    c.innerHTML = '<svg width="28" height="28" viewBox="0 0 24 24"><path d="M4 2 L4 19 L8.5 15 L11.5 22 L14.5 20.8 L11.6 14 L18 14 Z" fill="#fff" stroke="#111" stroke-width="1.4" stroke-linejoin="round"/></svg>';
    Object.assign(c.style, {position: 'fixed', left: '-40px', top: '-40px', zIndex: 2147483647,
      pointerEvents: 'none', transform: 'translate(-4px,-2px)', filter: 'drop-shadow(0 1px 2px rgba(0,0,0,.5))'});
    document.documentElement.appendChild(c);
    const ring = document.createElement('div');
    ring.id = 'demo-ring';
    Object.assign(ring.style, {position: 'fixed', width: '34px', height: '34px', borderRadius: '50%',
      border: '3px solid rgba(255,214,90,.95)', pointerEvents: 'none', zIndex: 2147483646,
      transform: 'translate(-50%,-50%) scale(.3)', opacity: 0, transition: 'transform .35s ease-out, opacity .35s ease-out'});
    document.documentElement.appendChild(ring);
    addEventListener('mousemove', e => { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; }, true);
    addEventListener('mousedown', e => {
      ring.style.transition = 'none'; ring.style.left = e.clientX + 'px'; ring.style.top = e.clientY + 'px';
      ring.style.opacity = 1; ring.style.transform = 'translate(-50%,-50%) scale(.3)';
      requestAnimationFrame(() => { ring.style.transition = 'transform .45s ease-out, opacity .45s ease-out';
        ring.style.transform = 'translate(-50%,-50%) scale(1.4)'; ring.style.opacity = 0; });
    }, true);
  };
  document.addEventListener('DOMContentLoaded', draw);
})();
"""

SEND_IDLE = "(document.querySelector('#chat-send')?.textContent||'').trim() === 'Send'"


class Session:
    def __init__(self, page, out):
        self.page, self.out = page, out
        self.events, self.frames = [], []
        self.mouse = (960, 540)
        self.thin = 0  # while the agent works, keep at most one frame per this many seconds

    def mark(self, name, t=None, **kw):
        self.events.append({"t": t or time.time(), "name": name, **kw})
        print(f"{time.strftime('%H:%M:%S')} {name} {kw or ''}", flush=True)

    async def start_screencast(self):
        self.cdp = await self.page.context.new_cdp_session(self.page)
        (self.out / "frames").mkdir(parents=True, exist_ok=True)

        async def on_frame(p):
            t = p["metadata"]["timestamp"]
            if self.thin and self.frames and t - self.frames[-1]["t"] < self.thin:
                try:
                    await self.cdp.send("Page.screencastFrameAck", {"sessionId": p["sessionId"]})
                except Exception:
                    pass
                return
            n = len(self.frames)
            name = f"{n:06d}.jpg"
            (self.out / "frames" / name).write_bytes(base64.b64decode(p["data"]))
            self.frames.append({"t": t, "f": name})
            try:
                await self.cdp.send("Page.screencastFrameAck", {"sessionId": p["sessionId"]})
            except Exception:
                pass

        self.cdp.on("Page.screencastFrame", lambda p: asyncio.ensure_future(on_frame(p)))
        await self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": QUALITY,
                                                      "maxWidth": 1920, "maxHeight": 1080, "everyNthFrame": 1})

    async def stop_screencast(self):
        await self.cdp.send("Page.stopScreencast")
        await asyncio.sleep(0.5)

    # ---- pointer ----

    async def move(self, x, y, s=None):
        x0, y0 = self.mouse
        d = math.hypot(x - x0, y - y0)
        s = s if s is not None else min(1.0, 0.25 + d / 2400)
        n = max(2, int(s * 60))
        for i in range(1, n + 1):
            u = i / n
            e = u * u * (3 - 2 * u)  # ease in and out
            await self.page.mouse.move(x0 + (x - x0) * e, y0 + (y - y0) * e)
            await asyncio.sleep(s / n)
        self.mouse = (x, y)

    async def centre(self, sel):
        loc = self.page.locator(sel).first
        await loc.scroll_into_view_if_needed()
        await asyncio.sleep(0.3)
        b = await loc.bounding_box()
        return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2

    async def click(self, sel):
        # Open the sidebar tab that holds the element, as a user would.
        pane = await self.page.evaluate("""s => { const e = document.querySelector(s);
            return e?.closest('#sidebar-layers-pane') ? 'layers' : e?.closest('#chat-messages, #chat-input-container') ? 'chat' : null; }""", sel)
        if pane and not sel.startswith('.sidebar-tab'):
            await self.ensure_tab(pane)
        x, y = await self.centre(sel)
        await self.move(x, y)
        await asyncio.sleep(0.2)
        await self.page.mouse.click(x, y)
        await asyncio.sleep(0.3)

    async def project(self, lnglat):
        return await self.page.evaluate("""([lng, lat]) => {
            const m = window.__demoMap, p = m.project([lng, lat]), r = m.getContainer().getBoundingClientRect();
            return [r.left + p.x, r.top + p.y];
        }""", lnglat)

    # ---- steps ----

    async def do_wait(self, st):
        await asyncio.sleep(st["s"])

    async def do_click(self, st):
        await self.click(st["sel"])

    async def do_toggle(self, st):
        """Turn a layer on or off from the View tab, opening its group first."""
        await self.ensure_tab("layers")
        sel = f'input[id^="toggle-"][id*="{st["match"]}"]'
        group = self.page.locator(f'details:has({sel})').first
        if await group.count() and not await group.evaluate("d => d.open"):
            await self.click_handle(group.locator("summary").first)
            await asyncio.sleep(0.6)
        label = self.page.locator(f'label:has({sel})').first
        await self.click_handle(label)

    async def click_handle(self, loc):
        await loc.scroll_into_view_if_needed()
        await asyncio.sleep(0.3)
        b = await loc.bounding_box()
        x, y = b["x"] + min(b["width"] / 2, 14), b["y"] + b["height"] / 2
        await self.move(x, y)
        await asyncio.sleep(0.2)
        await self.page.mouse.click(x, y)
        await asyncio.sleep(0.3)

    async def ensure_tab(self, tab):
        if not await self.page.evaluate(f"document.querySelector('.sidebar-tab[data-tab={tab}]').classList.contains('active')"):
            await self.click(f".sidebar-tab[data-tab={tab}]")
            await asyncio.sleep(0.6)

    async def do_wheel(self, st):
        """Zoom with the mouse wheel about a point until the map reaches a zoom."""
        x, y = await self.project(st["at"])
        await self.move(x, y)
        z0 = await self.page.evaluate("window.__demoMap.getZoom()")
        z1, n = st["zoom"], max(4, int(st["s"] / 0.05))
        for i in range(1, n + 1):
            want = z0 + (z1 - z0) * (i / n)
            z = await self.page.evaluate("window.__demoMap.getZoom()")
            dy = max(-240, min(240, -(want - z) * 180))
            if abs(dy) > 2:
                await self.page.mouse.wheel(0, dy)
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.4)
        # Off the map, so no feature tooltip stays open under the pointer.
        await self.move(1700, 300 if self.mouse[1] > 540 else 760)

    async def do_slide(self, st):
        """Drag a handle of the agent's slider to a value, moving the pointer along with it."""
        await self.ensure_tab("layers")
        inputs = self.page.locator(".reactive-controls input[type=range]")
        await inputs.first.wait_for(timeout=10000)
        h = inputs.nth(st.get("handle", 0))
        await h.scroll_into_view_if_needed()
        b = await h.bounding_box()
        lo, hi, v0 = await h.evaluate("e => [+e.min, +e.max, +e.value]")
        px = lambda v: b["x"] + 8 + (b["width"] - 16) * (v - lo) / (hi - lo)
        cy = b["y"] + b["height"] / 2
        await self.move(px(v0), cy)
        await self.page.mouse.down()
        n = max(4, int(st["s"] * 30))
        for i in range(1, n + 1):
            u = i / n
            v = round(v0 + (st["to"] - v0) * u * u * (3 - 2 * u))
            await h.evaluate("(e, v) => { e.value = v; e.dispatchEvent(new Event('input', {bubbles: true})); }", v)
            await self.page.mouse.move(px(v), cy)
            await asyncio.sleep(st["s"] / n)
        await self.page.mouse.up()
        self.mouse = (px(st["to"]), cy)
        await h.evaluate("e => e.dispatchEvent(new Event('change', {bubbles: true}))")

    async def do_ask(self, st):
        """Type a question to the agent and wait for its answer."""
        await self.ensure_tab("chat")
        await self.click("#chat-input")
        for _ in range(AGENT_TIMEOUT // 2):
            if await self.page.evaluate(SEND_IDLE):
                break
            await asyncio.sleep(2)
        await self.page.keyboard.type(st["text"], delay=32)
        await asyncio.sleep(0.6)
        self.mark(f"ask:{st['name']}", text=st["text"])
        await self.page.keyboard.press("Enter")
        t0 = time.time()
        await asyncio.sleep(2.0)
        self.thin = 0.25  # compose.py plays the wait much faster than real time
        await asyncio.sleep(2)
        idle_since = None
        while time.time() - t0 < AGENT_TIMEOUT:
            idle = await self.page.evaluate(SEND_IDLE)
            idle_since = (idle_since or time.time()) if idle else None
            self.thin = 0 if idle else 0.25
            if idle_since and time.time() - idle_since > 3:
                break
            await asyncio.sleep(0.5)
        else:
            self.mark(f"timeout:{st['name']}")
        self.thin = 0
        # The answer ended when the agent went idle, not when the wait confirmed it.
        t1 = idle_since or time.time()
        self.mark(f"done:{st['name']}", t=t1, seconds=round(t1 - t0, 1))

    async def do_read(self, st):
        """Scroll the chat from the question to the end of the answer, at reading pace."""
        await self.ensure_tab("chat")
        box = self.page.locator("#chat-messages")
        b = await box.bounding_box()
        await self.move(b["x"] + b["width"] * 0.6, b["y"] + b["height"] * 0.55)
        top = await box.evaluate("""m => {
            const q = [...m.querySelectorAll('*')].filter(e => e.offsetParent && /user/.test(e.className)).pop();
            return q ? q.offsetTop - m.offsetTop - 12 : m.scrollTop; }""")
        end = await box.evaluate("m => m.scrollHeight - m.clientHeight")
        await box.evaluate("(m, y) => m.scrollTo({top: y})", top)
        n = max(2, int(st["s"] * 30))
        for i in range(1, n + 1):
            u = i / n
            await box.evaluate("(m, y) => m.scrollTop = y", top + (end - top) * u * u * (3 - 2 * u))
            await asyncio.sleep(st["s"] / n)

    async def do_mark(self, st):
        self.mark(st["name"])


async def main(script, out):
    cfg = json.loads(Path(script).read_text())
    out.mkdir(parents=True, exist_ok=True)
    w, h = cfg.get("size", [1920, 1080])
    async with async_playwright() as p:
        kw = {"args": CHROME.get("args", CHROME_ARGS)}
        if CHROME.get("channel"):
            kw["channel"] = CHROME["channel"]
        browser = await p.chromium.launch(**kw)
        page = await browser.new_page(viewport={"width": w, "height": h})
        await page.add_init_script(INIT_JS)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)[:300]))
        s = Session(page, out)
        await page.goto(cfg["url"], wait_until="load")
        # Animated layers keep loading data, so map.loaded() may never settle.
        await page.wait_for_function("!!window.__demoMap", timeout=300000)
        await page.wait_for_function("!document.querySelector('.glen-boot, .glen-boot-bar')", timeout=300000)
        await page.wait_for_function(SEND_IDLE, timeout=300000)
        print("WebGL renderer:", await page.evaluate("""(() => { const g = document.createElement('canvas').getContext('webgl');
            const d = g.getExtension('WEBGL_debug_renderer_info'); return d ? g.getParameter(d.UNMASKED_RENDERER_WEBGL) : '?'; })()"""))
        await asyncio.sleep(3)
        await s.start_screencast()
        s.mark("start")
        try:
            for st in cfg["steps"]:
                await getattr(s, f"do_{st['do']}")(st)
        finally:
            # Keep what was recorded, even if a step failed.
            s.mark("stop")
            await s.stop_screencast()
            await browser.close()
            (out / "frames.json").write_text(json.dumps(s.frames))
            (out / "events.json").write_text(json.dumps(s.events, indent=1))
    dur = s.frames[-1]["t"] - s.frames[0]["t"] if s.frames else 0
    print(f"{len(s.frames)} frames over {dur:.0f} s, {len(s.frames) / max(dur, 1):.1f} fps; page errors {errors[:3]}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], Path(sys.argv[2])))
