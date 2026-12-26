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

## Delivered

- Web preview in `nx-d2`, served from `/work/wt/rail` with `/data/packs` (Qwen3.5-4B bf16). Before this it served the fixture. To go back, run `web-serve.sh` with `NX_PACKS_DIR` set to a fixture registry. The real pack was checked to load with the rail; `web_e2e` was not run on it.
- Native: `out/native/nx-native` and `nx-native.tgz` in the main checkout, SHA-256 of the binary `4288c5efb37dc1e46f8a7d3c92788d16541c368c52b714a537a82c2c28ee2ab4`. Its first frame was checked under Xvfb; clicks and keys were not driven natively.
