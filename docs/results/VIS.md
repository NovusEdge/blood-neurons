# VIS: visible neurons, spheres, settings and panning

## Why the points were invisible

| Cause | Measured |
| --- | --- |
| Normal neurons were size class 0: radius 1, sigma 0.5 | 3x3 kernel with neighbours at weight 35/255, so effectively 1 px |
| "3 radii by distance" (spec section 4) was not implemented | the class came from the kind of point, never from depth |
| Ramp low colour (22,34,110) | a single hit tonemaps to about (31,47,123), dim navy on black |
| `home_camera` framed the model's layer box with the vertical field of view only | on the 16-neuron fixture the points spanned about 40% of the height |

## How neurons are drawn

- Each neuron has a world radius (size setting x neuron spacing), so its size on screen follows perspective, up to 96 px.
- From 3 px it is a shaded sphere: a light from the upper left, a highlight and a darker rim. A depth test keeps the nearest one per pixel, with ties broken by point index, so frames do not depend on point order.
- Below 3 px it is an additive Gaussian, so a dense pack stays a cloud.
- Two tap budgets bound the frame. Glow points get a lower radius ceiling as more of them are on screen. Spheres all shrink by one factor when their total area is too large, and those under 3 px become glow. A minimum size of 3 px or more set by the user overrides both.
- Where glow points pile up, class 0 is dimmed by one exposure factor per frame, and points behind the camera target fade to 30%.
- The overview frames the bounding box of its cells, unless the user has already moved the camera.

On the full 295k home view neighbouring neurons are about 0.6 px apart, so they are drawn as glow there. Spheres appear when zoomed in far enough.

## Settings

The Settings button opens a panel beside the map. Changes apply while dragging, and nothing done on the panel orbits or pans the map.

| Control | Range | Default |
| --- | --- | --- |
| Sphere size, in neuron spacings | 0.1 to 2 | 0.5 |
| Minimum size | 1 to 8 px | 2 px |
| Brightness floor | 0.2 to 1 | 0.8 |
| Shading (0 is flat colour) | 0 to 1 | 1 |
| Style | Sphere, Glow, Flat | Sphere |
| Reset to defaults | | |

The settings are commands (`SetLook`, `ResetLook`), so takes record and replay them. They are not kept across sessions. The sliders are drawn in `pkg/view/settings.blood` because `ui.kit`'s slider is not exported by any package of ui 0.0.24.

## Panning

| Control | Effect |
| --- | --- |
| Arrow keys | Move the camera by 8% of the view height per press, repeating while held |
| `P` or the Pan button | Left drag pans instead of orbiting |
| `F` or the Recentre button | Fly to the selected neuron, or to the whole pack when none is selected |

Pan is a command (`Pan {dx, dy}`, in view heights). A pan is exact at the target's depth, and nearer points move further. Arrows do nothing while the search field has focus. ui 0.0.24 drag events carry no button or modifiers, so there is no right or shift drag. The browser host sends no arrow key codes, so the vendored `host.js` does (`web/vendor/ui-web.patch`).

The HUD shows frame time with one decimal.

## Timing

Native release build, one thread, 1280x720, 294,912 points, p50 of 60 frames, in the same Daytona sandbox. "Before" is `7b76d2e`, the Gaussian renderer. The web build was not timed at this size.

| Scene | Before | After |
| --- | --- | --- |
| A4 benchmark | 15.5 ms | 17.3 ms |
| Home view of 32 sheets x 9216 neurons | 11.1 ms | 11.9 ms |
| Mid distance | 5.9 ms | 8.9 ms |
| Near | 11.4 ms | 22.4 ms |
| Close | 11.5 ms | 22.4 ms |
| Home view, minimum size 3 px | | 22.5 ms |
| Home view, minimum size 8 px | | 55.5 ms |

Views where spheres cover much of the screen are about 6 ms over a 60 fps frame. Most of that is per-pixel work (depth buffer and shading), so lowering the sphere budget further gains little.

## Checks

- `scripts/check.sh` exits 0: 219 Blood tests, 188 pytest, 13 bun.
- The web e2e passes. It drags in pan mode, pans with an arrow key, drags the size slider, and checks that a drag and a wheel step on the settings panel leave the map unchanged.
- Native under Xvfb (X11): arrow keys pan, the Settings panel opens, the size slider changes the spheres while dragging, and a drag on the panel leaves the map unchanged. Wayland was not run.

Screenshots: `vis-spheres.png`, `vis-settings.png`, `vis-golden.png` (the glow path, unchanged).
