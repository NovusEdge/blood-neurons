# RAIL: map controls in a tool rail

Status: done. In sandbox `nx-rail`, `sh scripts/check.sh` exits 0 (222 Blood tests, 188 pytest, 13 bun) and `nx_tools.web_e2e` passes on the fixture pack. Screenshot: `docs/results/rail.png` (rail and open flyout over the fixture spheres).

## Changed

- `pkg/view/rail.blood` (new): a floating pill on the map's left edge with Orbit (O), Pan (H), a separator, Recentre (F), a separator and Settings, plus the settings flyout beside it.
- The settings panel is now a flyout over the map. `map_rect` takes no width for it.
- The top bar lost Pan, Recentre and Settings.
- `TogglePan` became `PickDrag { pan }`. `P` now picks Pan and no longer toggles back.
- Sliders are rounded, in the rail's accent (`#60a5fa`).
- The search results list is inset so the rail does not cover it.

## Icons

pkg/ui 0.0.24's `View.icon` names SF Symbols, which only macOS draws, so the four glyphs are strokes on `View.canvas`: a circle arrow with a centre dot, four arrows, a crosshair and two sliders. No font or dependency.

Each button is a `button_box` whose label has a clear ink, with the canvas drawn over it. The label is the button's accessible name, which `web_e2e` clicks by.

## Input

The pill and the flyout take presses, moves and wheel steps in `View.on_input`, so they do not fall through to the map. One thing still does: while a rail button holds a press that is dragged off the rail, the map is told where the pointer is, which updates the hover only.

## Deviations

- The tooltip is drawn by the app. No toolkit tooltip is exported.
- Settings has no key, so its tooltip is "Settings". It is hidden while the flyout is open, because the pointer is still on the button after the click and the tip covered the controls.
- Other rail tooltips overlap the flyout's left edge while hovering with the flyout open.
- The shadow is set but cannot be seen over the black map.
- `web_e2e` no longer expects the map to change when settings open or close.

## Real pack in the preview

`nx-d2` serves `/work/wt/rail` with `NX_PACKS_DIR=/work/packs`, a local copy of the pack (the `nx-data` volume is slow). Its `registry.json` lists Qwen3.5-4B first, so the page opens it, and `nx-tiny` second, selectable in the top bar. All 16 segments of the copy match the manifest's SHA-256.

`/work/packs` is not made by any script. After a sandbox is re-created, copy `/data/packs/qwen3.5-4b/bf16` there with parallel `cp` (6 s here, possibly from the volume's cache), copy `specs/fixtures/pack/tiny_zstd` to `tiny`, write `registry.json` with both entries, then run `NX_PACKS_DIR=/work/packs sh scripts/web-serve.sh`.

A Playwright run (headless Chromium, 1280 x 720, no GPU) reached `map chunks 32 of 32` with 150,001 points and no page error. `web_e2e` was not run on the real pack.

| Measure | On `localhost` | Through the preview URL, from the sandbox |
|---|---|---|
| Load to all map chunks, empty cache | 0.9 s | 4.8 s |
| HUD frame time, flight back to home | 17.2 ms | 19.1 ms |
| Animation frames over 20 ms during an orbit drag | 23 of 307, p95 33.4 ms | 12 of 308, p95 33.4 ms |

The HUD reads 0.0 ms at rest, because it times only the ticks of a camera flight, and a tick is held to 16 ms. So it is a floor on speed, not the render cost. The owner's network will set their load time.

## Native with the real pack

The pack is in `out/native/qwen3.5-4b/bf16/`; `manifest.json` and all 16 segments match their SHA-256. From `out/native`:

```sh
./nx-native --pack ./qwen3.5-4b/bf16 --hud
```

The same layout ran `--bench 300 --size 1280x720` in `nx-d2` (headless, 4 vCPU, no GPU), 294,912 points: whole frame p50 33.2 ms, p95 42.1 ms, of which splat p50 27.3 ms. It was not run on the laptop.

Another process was writing into the same `bf16` folder during the copy (it left `SHA256SUMS`). One segment failed its check while both wrote, and passes now.

## Delivered

- Native: `out/native/nx-native` and `nx-native.tgz` in the main checkout, SHA-256 of the binary `4288c5efb37dc1e46f8a7d3c92788d16541c368c52b714a537a82c2c28ee2ab4`. Its first frame was checked under Xvfb; clicks and keys were not driven natively.
