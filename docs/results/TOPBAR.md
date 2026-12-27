# TOPBAR: the top bar after designme's components

Status: done. In sandbox `nx-topbar`, `sh scripts/check.sh` exits 0 (226 Blood tests, 189 pytest) and `nx_tools.web_e2e` passes on the fixture pack.

Screenshots, real Qwen pack from the `nx-d2` preview at 1280 x 720: `docs/results/topbar.png` (at rest), `docs/results/topbar-open.png` (lens list), `docs/results/topbar-search.png` (results for `" the"`).

## Changed

- `pkg/view/topbar.blood`: a 48 point bar (was 44) with a hairline. Left, the pack picker (mark, name, variant, chevron). Centre, the search field with icon and clear button, the lens picker, and Plain / Supported as a segmented control with a sliding knob. Right, the engine status pill and the HUD icon button with its tooltip.
- `pkg/view/popover.blood`: the pack list, the lens list and the search results, each under its control. A backdrop below the bar takes the outside press; Escape and a press on empty bar close too.
- `pkg/view/controls.blood`: the shared button-with-drawn-face, skins, tooltip and icons.
- `pkg/view/rail.blood`: zoom moved to a two-button zoom bar at the map's bottom right. The rail stays four tools. Rail tooltips now use the shared tooltip.
- `ViewMsg` gained `ToggleMenu`, `CloseMenu` and `ClearField`; `UiState` gained `menu` and `results_hidden`. No `Command` changed.
- Web e2e: zoom buttons by their new names, and a new lens-picker check.

## Values used

Geometry is from designme's Blueprint component CSS (`components/<name>.html`, `components/assets/core.css` in `bydesignme/designme-dev`, MIT).

| Part | Value |
|---|---|
| Search box | radius 10 (`--dm-r-field`), 12 left padding, 13.5 text, 16 icon. Height 36, not the 40 of `--dm-field-h`, to leave air in a 48 bar |
| Results | 6 under the box, 6 list padding, 11.5 muted heading, 13 rows |
| Picker trigger | 32 high pill, padding 0/10/0/6, gap 7, 1 point hairline, 20 point mark with an 11 point letter |
| Picker list | radius 18 (`--dm-pop-r`), padding 6, row radius 12 |
| Segmented control | 3 track padding, 30 high segments, 13 text, pill knob |
| Status pill | 8 point dot, gap 8. 32 high, not 40, to match the other controls |
| Tooltip | radius 8, 12 text, about 6/9 padding |
| Zoom bar | pill, padding 4, 32 point buttons |

Colours are the tool rail's, so bar, popovers and rail match: bar `#18181b`, controls and popovers `#27272a`, hairline `#3f3f46` (stronger `#71717a`), accent `#60a5fa` in place of Blueprint's lime, hover and press white at 6% and 12%, selected accent at 12/18/26%, text from `ui.Theme.dark()`. Blueprint's greys (`#262626` surface, `#333333` line) were not used for that reason.

The font is pkg/ui's (the system sans-serif). Result neuron ids use its mono face.

## Deviations

- `ui.kit` is still not exported by any 0.0.24 package, so the popover, segmented control and tooltip are built on pkg/ui primitives. The toolkit has no text truncation, so `words_in` cuts with an ellipsis itself.
- Tooltips show at once, with no hover delay: the web host has no timers for one.
- No list enter animation, no hover glide, no arrow-key movement in the lists. Tab and Enter work.
- The status pill reports only; its six agent states map to none, connecting, failed, exact, mismatch and blocked.
- The results close on a pick (the old list stayed open). Enter or typing brings them back. The old "Clear" row is the field's clear button.
- No zoom percentage or undo and redo in the zoom bar: the app has no zoom level to show and no history.
- `nx-native --pack` has no registry, so it shows no pack picker, as before.
- `bar_layout` computes where the search field and lens picker sit, because `draw` cannot ask for a laid-out rect. Checked at 1280 and 1024 wide; far below that the right side runs off.

## Delivered

- Preview on `nx-d2`: https://8080-ncwnnjqw2rdpk02k.daytonaproxy01.eu, now serving `/work/wt/topbar` with `NX_PACKS_DIR=/work/packs`.
- Native: `out/native/nx-native` and `nx-native.tgz` in the main checkout, binary SHA-256 `2f08180423e7a32c77751a8c874edcbe724aac8cc3a148aab60cba08931dd818`. Its first frame was checked under Xvfb; clicks and keys were not driven natively.
