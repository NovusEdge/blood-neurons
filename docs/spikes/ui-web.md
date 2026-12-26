# Spike: `ui.web` with a map canvas and a JS fetch bridge

Blood 0.0.23, headless Chrome for Testing 161 in a Daytona sandbox, 2026-12-26.

The spike works. A button in the Blood UI range-fetches `testdata/range.bin` through `web/bridge.js`, the app shows the SHA-256 of bytes 100-199 (it matches `hashlib`), and a canvas placed at the `View.surface` slot draws 10,000 points rendered in wasm.

Evidence: `docs/spikes/ui-web-smoke.png` (screenshot after the pointer test) and `docs/spikes/ui-web-smoke.log` (smoke report, including the `206 bytes=100-199` response).

## Questions

### Q1. Can an app reach its own exports without patching the `ui.web` JS?

No. `openWindow` keeps the exports private and `start` returns only a teardown function. The patch (`web/vendor/ui-web.patch`) changes 5 lines in two files:

- `openWindow` takes `hooks` and calls `hooks.onOpen(exports, handle)`.
- `start` passes `opts.onOpen` through and calls `opts.onFrame(frame)` after each paint.
- `host.js` skips its own auto-start when `#surface` has `data-manual-start`. Without this, importing `host.js` starts a second host with no hooks.

An `onFrame` hook that allocates wasm memory can grow it and detach the frame's plane views, which the host still reads after the hook returns. `web/main.js` therefore does its allocations in a microtask.

### Q2. Does `frame.surfaces` give the slot rect in CSS pixels, with the right clip?

The rect is in CSS pixels relative to `#surface`: `[0, 80, 1248, 360]` at a 1280 px viewport and `[0, 80, 768, 360]` at 800 px, the same at DPR 1 and 2.

The clip was `[0, 0, 0, 0]` in every case, including with `#surface` shrunk to 300 px so that the slot overflowed it. So the host viewport is not reported as a clip. The page clips the map itself with `overflow: hidden` on `#stage`. A slot inside a `scroll` container was not tested; D2 needs that test before putting the map in one.

### Q3. Which stacking works?

Both. The ui canvases paint nothing over the slot, so the map canvas under `#surface` and over it with `pointer-events: none` produce byte-identical screenshots. The page uses "over".

The map canvas cannot live inside `#surface`: the host's resize handler sets `width` and `height` on every canvas under it, which clears the map, and its injected CSS stretches them to the full surface. `#map` is a sibling of `#surface` inside `#stage`. This differs from the plan.

### Q4. Do pointer moves, drags and wheel reach a `View.surface` node?

Yes, through `v.on_input` and `v.on_drag` placed directly after `v.surface`. Two hovers, one press-drag-release of 5 steps and one wheel tick gave `move 3 wheel 1 drag 1/5/1` (drag start/move/end). The drag delivered all 5 moves to `on_drag`, while `on_input` counted only one move beyond the two hovers. D2 should take drags from `on_drag` and use `on_input` for hover and wheel. `on_input` returns `.Pass` for button events so that `on_drag` still sees them. No wrapper node was needed.

### Q5. Does a `cmds.after` timer wake the host while a fetch is in flight?

Yes. The smoke test holds the response for 500 ms; the app's 16 ms timer keeps stepping and picks up the reply. No third hook is needed.

### Q6. Is `Range` honoured through the Daytona preview URL?

Yes. `GET` with `Range: bytes=100-199` on the signed preview URL returned `206`, `content-range: bytes 100-199/4096` and 100 bytes. A browser user agent gets the page itself, with no interstitial.

## Measurements

| What | Value |
|---|---|
| `surface.wasm` | 781,564 bytes, 0 imports |
| `step_surface`, pointer move, mean of 100 | 0.02 to 0.04 ms |
| `step_surface`, resize, mean of 100 | 0.015 to 0.025 ms |
| `nx_render` at 960 x 540, median of 20 | 2 to 5 ms |
| Renderer | Canvas 2D (headless Chrome has no WebGPU adapter) |

The plan asked for a median `step_surface` time. One step is shorter than the browser's timer resolution, so the figure is a mean over a batch. The UI here has four nodes, so these numbers say little about the real app. The WebGPU path was not exercised.

## Notes for D2

- `MapCanvas.place` clamps the backing size in JS, per axis, so a DPR 2 slot of 1248 x 360 becomes 1920 x 720 and is stretched. D2 moves the clamp into Blood and should scale both axes by one factor.
- The status line is cut off at about 500 px although the column is 1248 px wide (visible in the screenshot). Not investigated.
- Test hook: `window.nxFrame` exposes the painted text runs and surfaces, because labels are canvas pixels. The mirror has controls only.

## Upstream issue draft (for the owner to file)

> **ui.web: let an app reach its own exports and follow surface placements**
>
> An app built on `pkg/ui/web/js` can add wasm exports, but it can't call them: `openWindow` keeps the instance private and `start()` returns only a teardown. It also has no way to know when a frame was painted, which it needs to position its own element at a `View.surface` slot.
>
> Two hooks would cover it:
>
> - `start({ onOpen(exports, handle) })`, called once after `open_surface`
> - `start({ onFrame(frame) })`, called after each paint; `frame.surfaces` already has the placements
>
> Two related things I ran into:
>
> - `host.js` starts itself on import whenever `#surface` exists, so a page that wants to call `start` with options has to patch that out. An opt-out attribute would do.
> - Calling `blood_alloc` from `onFrame` can grow memory and detach the frame's plane views while `send()` is still using them. Calling the hook at the end of `send()`, or documenting that hooks must defer allocations, would avoid it.
