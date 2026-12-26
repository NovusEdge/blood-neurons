"""Headless check of the ui.web spike: the button's range fetch reaches the app, the map canvas
draws at the View.surface slot, and the answers to the spike's browser questions are measured.

Run in the sandbox after scripts/web-build.sh and scripts/web-serve.sh:
    uv run --with playwright python -m nx_tools.web_smoke
"""

import hashlib
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "http://localhost:8080/"
ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "out" / "web"
EXPECTED = "sha256 " + hashlib.sha256(bytes(i % 251 for i in range(100, 200))).hexdigest()

TEXTS = "() => window.nxFrame?.texts ?? []"
SLOT = "() => window.nxFrame?.surfaces.find(s => s.slotId === 1)"

LIT_PIXELS = """() => {
  const c = document.getElementById('map')
  if (!c.width) return 0
  const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data
  let lit = 0
  for (let i = 0; i < d.length; i += 4) if (d[i] === 255) lit++
  return lit
}"""

TIMINGS = """async () => {
  const bytes = await (await fetch('surface.wasm')).arrayBuffer()
  const { module, instance: { exports: e } } = await WebAssembly.instantiate(bytes, {})
  e.__wasm_call_ctors?.()
  const handle = e.open_surface(1248, 520, 0)
  const header = e.blood_alloc(128, 16) >>> 0
  let clock = 0n
  const step = (kind, a, b) => {
    if (!e.step_surface(handle, (clock += 16000000n), kind, 0, a * 16, b * 16, header, 32)) {
      throw Error('step_surface rejected the frame')
    }
  }
  step(2, 1248, 520)
  // A single step is shorter than the browser's timer resolution, so time batches of 100.
  const mean = fn => {
    const start = performance.now()
    for (let i = 0; i < 100; i++) fn(i)
    return (performance.now() - start) / 100
  }
  const moveMs = mean(i => step(3, 20 + i, 200))
  const resizeMs = mean(i => step(2, 1248 - (i % 2), 520))
  const renders = []
  for (let i = 0; i < 20; i++) {
    const start = performance.now()
    // Alternating the width forces a redraw.
    e.nx_render(handle, 960 - (i % 2), 540)
    renders.push(performance.now() - start)
  }
  const median = xs => xs.sort((x, y) => x - y)[xs.length >> 1]
  return {
    wasm_bytes: bytes.byteLength,
    imports: WebAssembly.Module.imports(module).length,
    step_surface_pointer_move_mean_ms: moveMs,
    step_surface_resize_mean_ms: resizeMs,
    nx_render_960x540_median_ms: median(renders),
  }
}"""


def open_page(browser, width, height, dpr, log):
    context = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=dpr)
    page = context.new_page()
    page.on("console", lambda m: log.append(f"console {m.type}: {m.text}"))
    page.on("pageerror", lambda err: log.append(f"pageerror: {err}"))
    page.on(
        "response",
        lambda r: log.append(
            f"range {r.status} {r.request.headers.get('range')} {r.headers.get('content-range')}"
        )
        if r.url.endswith("range.bin")
        else None,
    )
    page.goto(URL)
    page.wait_for_function("() => window.nxFrame?.surfaces.length > 0", timeout=20000)
    return page


def center(box):
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def fetch_through_button(page):
    # Holding the response back for many frames shows the app's timer wakes the host while a
    # fetch is in flight; a local server otherwise answers before the first timer fires.
    page.evaluate(
        "() => { const real = window.fetch; window.fetch = async (...args) => {"
        " await new Promise(done => setTimeout(done, 500)); return real(...args) } }"
    )
    button = page.get_by_role("button", name="Fetch bytes 100-199")
    # The mirror button has pointer-events: none, so this is a real click that Blood hit-tests.
    page.mouse.click(*center(button.bounding_box()))
    page.wait_for_function(
        "() => window.nxFrame.texts.some(t => t.startsWith('sha256 ') || t.startsWith('fetch failed'))",
        timeout=10000,
    )
    return next(t for t in page.evaluate(TEXTS) if t.startswith(("sha256 ", "fetch failed")))


def pointer_events(page):
    x, y = center(page.locator("#map").bounding_box())
    page.mouse.move(x - 40, y)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 30, y + 20, steps=5)
    page.mouse.up()
    page.mouse.wheel(0, 120)
    page.wait_for_timeout(300)
    return next((t for t in page.evaluate(TEXTS) if t.startswith("move ")), None)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    report = {}
    failures = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width, height, dpr in [(1280, 720, 1), (800, 700, 1), (1280, 720, 2), (800, 700, 2)]:
            log = []
            page = open_page(browser, width, height, dpr, log)
            page.wait_for_timeout(200)
            slot = page.evaluate(SLOT)
            key = f"{width}x{height}@{dpr}"
            report[key] = {
                "slot": slot,
                "map_backing": page.evaluate(
                    "() => [document.getElementById('map').width, document.getElementById('map').height]"
                ),
                "lit_pixels": page.evaluate(LIT_PIXELS),
                "status": fetch_through_button(page),
                "log": log,
            }
            if report[key]["status"] != EXPECTED:
                failures.append(f"{key}: status {report[key]['status']!r}")
            if not report[key]["lit_pixels"]:
                failures.append(f"{key}: map canvas is blank")
            if any(line.startswith("pageerror") for line in log):
                failures.append(f"{key}: page error")
            if (width, dpr) == (1280, 1):
                page.screenshot(path=OUT / "smoke.png")
                report["events_map_over"] = pointer_events(page)
                page.screenshot(path=OUT / "stack-over.png")
                page.evaluate(
                    "() => { const m = document.getElementById('map');"
                    " m.parentNode.insertBefore(m, document.getElementById('surface')); m.style.zIndex = 0 }"
                )
                page.screenshot(path=OUT / "stack-under.png")
                report["timings"] = page.evaluate(TIMINGS)
                # Shorter than the content, to see how an overflowing slot is reported.
                page.evaluate("() => { document.getElementById('surface').style.height = '300px' }")
                page.wait_for_timeout(300)
                report["slot_in_300px_surface"] = page.evaluate(SLOT)
            page.context.close()
        browser.close()
    print(json.dumps(report, indent=1))
    if failures:
        sys.exit("\n".join(failures))
    print("range sha256 ok")


if __name__ == "__main__":
    main()
