"""End-to-end check of the web app in headless Chromium: load a pack, fly through it, search,
select, hover, zoom, orbit, and reload from the cache.

Run in the sandbox after scripts/web-build.sh and scripts/web-serve.sh:
    uv run --with playwright python -m nx_tools.web_e2e

NX_QUERY is the search text; its default matches a token of the tiny fixture pack. For the real
pack use NX_QUERY=" the".
"""

import json
import os
import re
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urljoin

from playwright.sync_api import sync_playwright

BASE = os.environ.get("NX_URL", "http://localhost:8080/")
URL = BASE + "?hud=1&debug=1"
QUERY = os.environ.get("NX_QUERY", " cat")
OUT = Path(__file__).resolve().parents[3] / "out" / "web"

SIZE_SLIDER_ABOVE_STYLE = 185
TEXTS = "() => window.__nxFrame?.texts ?? []"
SLOT = "() => window.__nxFrame?.surfaces.find(s => s.slotId === 1 && s.visible)?.rect"
# Backing size of the map canvas, and how many pixels differ from its top left one.
MAP = """() => {
  const c = document.getElementById('map')
  const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data
  let drawn = 0
  for (let i = 0; i < d.length; i += 4) if (d[i] !== d[0] || d[i + 1] !== d[1] || d[i + 2] !== d[2]) drawn++
  return { w: c.width, h: c.height, drawn }
}"""
PIXELS = "() => document.getElementById('map').toDataURL()"
# Brightness-weighted centre of what is drawn, in backing pixels.
CENTRE = """() => {
  const c = document.getElementById('map')
  const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data
  let x = 0, y = 0, sum = 0
  for (let i = 0; i < d.length; i += 4) {
    const w = d[i] + d[i + 1] + d[i + 2]
    x += w * ((i / 4) % c.width); y += w * Math.floor(i / 4 / c.width); sum += w
  }
  return [x / sum, y / sum]
}"""


def fetch_json(path):
    with urllib.request.urlopen(urljoin(BASE, path)) as res:
        return json.load(res)


def wait_text(page, pattern, timeout=20000):
    handle = page.wait_for_function(
        "p => (window.__nxFrame?.texts ?? []).find(t => new RegExp(p).test(t))", arg=pattern, timeout=timeout
    )
    return handle.json_value()


def click(page, locator):
    # Mirror controls have pointer-events: none, so this is a real click that Blood hit-tests.
    box = locator.bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


def map_changes(page, action):
    before = page.evaluate(PIXELS)
    action()
    page.wait_for_function("before => document.getElementById('map').toDataURL() !== before", arg=before, timeout=5000)


def shift(page, action):
    """How far `action` moved the drawn picture. The pointer is parked on the top bar for both
    readings, because a hovered neuron's link lines outweigh the points."""

    def centre():
        page.mouse.move(900, 10)
        page.wait_for_timeout(300)
        return page.evaluate(CENTRE)

    before = centre()
    map_changes(page, action)
    after = centre()
    return [round(after[0] - before[0], 1), round(after[1] - before[1], 1)]


def check_pan(page, check):
    """The rail's Pan tool drags the picture with the pointer, and an arrow key moves the camera its
    way."""
    x, y, w, h = page.evaluate(SLOT)
    # Framing leaves only a few percent of margin, and a point panned off screen drags the centre
    # the other way.
    zoom_out = page.get_by_role("button", name="Zoom out", exact=True)
    for _ in range(2):
        map_changes(page, lambda: click(page, zoom_out))
        page.wait_for_timeout(1000)
    click(page, page.get_by_role("button", name="Pan", exact=True))

    def drag():
        page.mouse.move(x + w / 2, y + h / 2)
        page.mouse.down()
        page.mouse.move(x + w / 2 + 24, y + h / 2 + 12, steps=6)
        page.mouse.up()

    moved = shift(page, drag)
    # A pan is exact at the target's depth only, and nearer points move further.
    check(12 < moved[0] < 40 and 4 < moved[1] < 22, f"a (24, 12) pan drag moved the picture by {moved}")
    click(page, page.get_by_role("button", name="Orbit", exact=True))
    arrowed = shift(page, lambda: page.keyboard.press("ArrowRight"))
    check(arrowed[0] < -15 and abs(arrowed[1]) < 12, f"ArrowRight moved the picture by {arrowed}")
    try:
        map_changes(page, lambda: page.keyboard.press("f"))
    except Exception:
        check(False, "F did not recentre")
    page.wait_for_timeout(1500)
    return {"drag": moved, "arrow": arrowed}


def check_settings(page, check):
    """A slider changes the map while it is dragged, and nothing on the flyout or the rail moves the
    camera."""
    page.mouse.move(900, 10)
    page.wait_for_timeout(300)
    page.screenshot(path=OUT / "e2e-spheres.png")
    # From home a real pack's spheres stay at the minimum pixel size whatever the slider says, so
    # the size only shows up close.
    check(page.evaluate("() => window.__nxCommand({FlyToNeuron: {id: 0}})"), "FlyToNeuron refused")
    page.wait_for_timeout(2000)
    settings =page.get_by_role("button", name="Settings", exact=True)
    slot = page.evaluate(SLOT)
    click(page, settings)
    page.get_by_role("button", name="Sphere", exact=True).wait_for(state="attached", timeout=5000)
    check(page.evaluate(SLOT) == slot, "opening the flyout took room from the map")
    # The sliders have no mirror node; the style buttons under them do.
    style = page.get_by_role("button", name="Sphere", exact=True).bounding_box()
    left, y = style["x"], style["y"] - SIZE_SLIDER_ABOVE_STYLE

    def drag_size():
        page.mouse.move(left + 72, y)
        page.mouse.down()
        page.mouse.move(left + 192, y, steps=6)

    try:
        map_changes(page, drag_size)
    except Exception:
        check(False, "dragging the size slider did not change the map")
    page.mouse.up()
    page.wait_for_timeout(300)
    page.screenshot(path=OUT / "e2e-settings.png")
    # Back out before the next part: a drag off the rail still moves the hover, which up close
    # redraws a neuron's links.
    check(page.evaluate("() => window.__nxCommand({Home: {}})"), "Home refused")
    page.wait_for_timeout(2000)

    rail = page.get_by_role("button", name="Orbit", exact=True).bounding_box()
    # The flyout's "Style" heading, and the rail's first button.
    for x0, y0 in [(left + 72, style["y"] - 18), (rail["x"] + 16, rail["y"] + 16)]:
        # A drag off the rail tells the map where the pointer is. Starting with no neuron hovered,
        # that changes nothing on screen.
        page.mouse.move(1270, 60)
        page.mouse.move(x0, y0)
        page.wait_for_timeout(300)
        before = page.evaluate(PIXELS)
        page.mouse.down()
        page.mouse.move(x0 + 120, y0 + 20, steps=6)
        page.mouse.up()
        page.mouse.move(x0, y0)
        page.mouse.wheel(0, 120)
        page.wait_for_timeout(700)
        check(page.evaluate(PIXELS) == before, f"a drag or wheel at {(x0, y0)} moved the map")
    click(page, page.get_by_role("button", name="Reset to defaults"))
    page.wait_for_timeout(300)
    click(page, settings)
    page.wait_for_timeout(500)


def check_lens(page, check, manifest):
    """The lens list opens under its trigger, a pick changes the lens, and Escape or a press on the
    map closes it without moving the camera."""
    names = [lens["name"] for lens in manifest["descriptor"].get("lenses") or manifest["lenses"]]
    first, other = names[0], names[-1]

    def trigger(name):
        return page.get_by_role("button", name=f"Lens {name}", exact=True)

    row = page.get_by_role("button", name=other, exact=True)

    def open_list(name):
        click(page, trigger(name))
        row.wait_for(state="attached", timeout=5000)

    def closed(message):
        page.wait_for_timeout(500)
        check(row.count() == 0, message)

    open_list(first)
    page.wait_for_timeout(300)
    page.screenshot(path=OUT / "e2e-lens.png")
    click(page, row)
    trigger(other).wait_for(state="attached", timeout=5000)
    closed("the lens list stayed open after a pick")

    open_list(other)
    page.keyboard.press("Escape")
    closed("Escape did not close the lens list")

    open_list(other)
    x, y, w, h = page.evaluate(SLOT)
    page.mouse.move(x + w / 2, y + h / 2)
    page.wait_for_timeout(300)
    before = page.evaluate(PIXELS)
    page.mouse.down()
    page.mouse.move(x + w / 2 + 120, y + h / 2 + 40, steps=8)
    page.mouse.up()
    closed("a press on the map did not close the lens list")
    check(page.evaluate(PIXELS) == before, "the press that closed the lens list moved the map")


def check_shape(page, check):
    """The frame must keep the slot's aspect ratio, or the map is stretched."""
    slot, frame = page.evaluate(SLOT), page.evaluate(MAP)
    ratio = slot[2] / slot[3]
    check(abs(frame["w"] / frame["h"] - ratio) < 0.01 * ratio, f"frame {frame} does not fit slot {slot}")
    check(frame["w"] <= 1280 and frame["h"] <= 720, f"frame {frame} is above the cap")
    check(frame["drawn"] > 0, f"map canvas is blank: {frame}")
    return {"slot": slot, "frame": frame}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    model = fetch_json("packs/registry.json")["models"][0]
    manifest = fetch_json(f"packs/{model['pack']}manifest.json")
    layers = sum(1 for c in manifest["chunks"] if c["kind"] == "map_layer")
    report = {"model": model["name"], "map_chunks": layers}
    failures, errors = [], []

    def check(ok, message):
        if not ok:
            failures.append(message)

    def watch(page):
        page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
        page.on("console", lambda m: errors.append(f"console error: {m.text}") if m.type == "error" else None)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 720})
        page = context.new_page()
        watch(page)
        page.goto(URL)

        page.get_by_role("button", name=f"{model['name']} {model['variant']}").wait_for(state="attached", timeout=60000)
        # "0 of 0" shows until the manifest is in, and commands are refused until then.
        wait_text(page, f"^map chunks \\d+ of {layers}$", 60000)
        for layer in range(manifest["descriptor"]["topology"]["layers"]):
            check(page.evaluate("l => window.__nxCommand({FlyToLayer: {layer: l}})", layer), f"FlyToLayer {layer} refused")
            page.wait_for_timeout(50)
        wait_text(page, f"^map chunks {layers} of {layers}$", 60000)
        page.wait_for_timeout(1500)
        report["overview"] = check_shape(page, check)
        # The FlyToLayer commands above left the camera on the last layer.
        check(page.evaluate("() => window.__nxCommand({Home: {}})"), "Home refused")
        page.wait_for_timeout(2000)
        report["pan"] = check_pan(page, check)
        check_settings(page, check)
        check_lens(page, check, manifest)

        # The HUD draws over the bottom left of the map, so a map canvas on top would hide it.
        corner = {"x": 0, "y": 720 - 140, "width": 260, "height": 140}
        with_hud = page.screenshot(clip=corner)
        click(page, page.get_by_role("button", name="HUD"))
        page.wait_for_timeout(500)
        check(page.screenshot(clip=corner) != with_hud, "toggling the HUD changed nothing on screen")
        click(page, page.get_by_role("button", name="HUD"))

        search = page.get_by_role("textbox")
        click(page, search)
        page.keyboard.type(QUERY)
        page.keyboard.press("Enter")
        hit = page.get_by_role("button", name=re.compile(r"^L\d\d .*(exact|prefix|substring)")).first
        hit.wait_for(state="attached", timeout=20000)
        report["first_hit"] = hit.get_attribute("aria-label")
        click(page, hit)
        report["panel"] = wait_text(page, r"^L\d\d (E\d+ )?N\d{4}$")
        # The camera flies to the neuron, which ends up in the middle of the now narrower map.
        page.wait_for_timeout(2000)
        x, y, w, h = page.evaluate(SLOT)
        check(hit.count() == 0, "the results stayed open after a pick")
        before = set(page.evaluate(TEXTS))
        page.mouse.move(x + w / 2 - 30, y + h / 2)
        page.mouse.move(x + w / 2, y + h / 2)
        report["tooltip"] = wait_text(page, r"^[+-] \"")
        report["tooltip_new_texts"] = sorted(set(page.evaluate(TEXTS)) - before)
        page.screenshot(path=OUT / "e2e.png")

        # Blur the search field, which would take + and - as text.
        page.mouse.click(x + w - 20, y + h - 20)
        for key in ["+", "-"]:
            try:
                map_changes(page, lambda: page.keyboard.press(key))
            except Exception:
                failures.append(f"key {key} did not move the camera")
        page.mouse.move(x + w / 2, y + h / 2)
        for label, action in [
            ("wheel", lambda: page.mouse.wheel(0, 120)),
            ("zoom button", lambda: click(page, page.get_by_role("button", name="Zoom in", exact=True))),
        ]:
            try:
                map_changes(page, action)
            except Exception:
                failures.append(f"{label} did not move the camera")

        def drag():
            page.mouse.move(x + w / 2, y + h / 2)
            page.mouse.down()
            page.mouse.move(x + w / 2 + 120, y + h / 2 + 40, steps=8)
            page.mouse.up()

        try:
            map_changes(page, drag)
        except Exception:
            failures.append("drag did not orbit")

        report["wasm_memory_bytes"] = page.evaluate("() => window.__nxMemory()")
        report["js_heap_bytes"] = page.evaluate("() => performance.memory?.usedJSHeapSize ?? null")

        # Same context, so the Cache API still holds the chunks.
        page.wait_for_timeout(1000)
        requested = []
        page.on("request", lambda r: requested.append(r.url) if "/packs/" in r.url else None)
        page.reload()
        wait_text(page, f"^map chunks {layers} of {layers}$", 60000)
        page.wait_for_timeout(1000)
        segments = [u for u in requested if "/seg/" in u]
        report["reload_requests"] = sorted({u.split("/packs/")[1] for u in requested})
        check(not segments, f"reload fetched {len(segments)} segment ranges again")
        context.close()

        for width, height, dpr in [(2560, 1440, 3), (1, 1, 1)]:
            context = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=dpr)
            page = context.new_page()
            watch(page)
            page.goto(URL)
            page.wait_for_function("() => window.__nxFrames > 0", timeout=60000)
            page.wait_for_timeout(2000)
            key = f"{width}x{height}@{dpr}"
            report[key] = {"frames": page.evaluate("() => window.__nxFrames")}
            if width > 1:
                report[key].update(check_shape(page, check))
                page.screenshot(path=OUT / "e2e-dpr3.png")
            context.close()
        browser.close()

    failures += errors
    print(json.dumps(report, indent=1))
    if failures:
        sys.exit("\n".join(failures))
    print("web e2e ok")


if __name__ == "__main__":
    main()
