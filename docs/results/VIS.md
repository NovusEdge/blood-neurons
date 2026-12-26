# VIS: visible points and panning

## Why the points were invisible

| Cause | Measured |
| --- | --- |
| Normal neurons were size class 0: radius 1, sigma 0.5 | 3x3 kernel with neighbours at weight 35/255, so effectively 1 px |
| "3 radii by distance" (spec section 4) was not implemented | the class came from the kind of point, never from depth |
| Ramp low colour (22,34,110) | a single hit tonemaps to about (31,47,123), dim navy on black |
| `home_camera` framed the model's layer box with the vertical field of view only | on the 16-neuron fixture the points spanned about 40% of the height |

On a real 295k pack at the home view (distance about 88, 676 px high) a layer sheet is about 56 px and neighbouring neurons are about 0.6 px apart, so radius cannot simply be raised for every view.

## Fixes

- Radius follows depth: `0.05 * focal / depth`, clamped to 2..6 px.
- The ceiling drops to 3 px above 30,000 visible points, and radius becomes 1 above 100,000.
- Where points pile up, class 0 is dimmed by one exposure factor per frame, and points behind the camera target fade to 30%.
- The low colour is now (70,116,204).
- The overview frames the bounding box of its cells, unless the user has already moved the camera.

### Limits

- With more than 100,000 points in view, class 0 points are 1 px radius (3x3), below the 2 px floor used elsewhere. A larger radius did not fit the frame budget.
- The radius steps at 30,000 and 100,000 visible points, which can show as a pop while zooming.
- In a fully dense home view, single bright neurons barely stand out.
- Looking face-on through all layers, the centre still saturates to a white block.

## Timing

Release build, one thread, 1280x720, 294,912 points, 60 frames, three interleaved runs of base `80febb8` and this branch in the same Daytona sandbox. Milliseconds, p50.

| Scene | Before | After |
| --- | --- | --- |
| A4 benchmark (three size classes in equal thirds) | 12.5 to 12.7 | 15.2 to 15.8 |
| A4 points, all class 0 | 9.2 to 9.6 | 12.7 to 13.1 |
| Home view of 32 sheets x 9216 neurons | 8.5 to 9.2 | 11.3 to 11.8 |
| Mid distance | 4.6 to 4.9 | 6.0 to 6.2 |
| Near | 8.9 to 9.4 | 11.6 to 11.9 |

The splat renderer is about 30% slower. The realistic home view is at the 11.5 ms budget and the A4 synthetic is over it; A4p had already measured that one at 12.4 ms.

## Golden frame

`docs/results/vis-golden.png` (320x180, the 2000-point test cloud) shows soft overlapping dots in blue, violet, pink and white on black, separate at the edges and near white in the dense centre.

## Panning

| Control | Effect |
| --- | --- |
| Arrow keys | Move the camera by 8% of the view height per press, repeating while held |
| `P` or the Pan button | Left drag pans instead of orbiting |
| `F` or the Recentre button | Fly to the selected neuron, or to the whole pack when none is selected |

Pan is a command (`Pan {dx, dy}`, in view heights), so takes carry it. A pan is exact at the target's depth, and nearer points move further. Arrows do nothing while the search field has focus. Right drag and shift drag are not possible because ui 0.0.24 drag events carry no button or modifiers.

The browser host of ui 0.0.24 sends no arrow key codes, so the vendored `host.js` now does (`web/vendor/ui-web.patch`).

## Checks

- `scripts/check.sh` exits 0: 207 Blood tests, 188 pytest, bun with no failures.
- The web e2e passes. It drags (24, 12) in pan mode and the picture moves (24.8, 12.5); ArrowRight moves it (-56.3, -0.1).

## What to try

1. Open the preview and check that the whole pack fills the view.
2. Zoom in and out with the wheel and watch the dot size.
3. Press `P` and drag, then use the arrows, then `F`.
4. Select a neuron, pan away and press `F`.
