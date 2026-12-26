# U1: owner input spike logs (2026-12-26)

Laptop (Wayland), Blood 0.0.24, spike build `09fd575a…`.

## Latest run

- Default mode: moves 207, drag starts 3, drag moves 209, drag ends 3, wheels 92; no downs or ups (`on_drag` owns the press).
- `--raw`: moves 194, moves while held 89, downs 4, ups 4, wheels 66; no drags (`on_input` consumes `Down`).

## Earlier run

No log file kept; counts as reported by the dispatcher.

- Default mode: moves 458, drag starts 29, drag moves 689, wheels 0 (the owner did not scroll).
- `--raw`: downs 1, ups 1, moves while held 179.

## drag.log (latest, default mode)

```
size 1280x720, frames 547
replace_image us: p50 1272 p95 1527 max 3247
turn (draw, present, poll) us: p50 11259 p95 11917
events: moves 207, moves while held 0, downs 0, ups 0, wheels 92, drag starts 3, drag moves 209, drag ends 3
  drag start at 150.4375,194.9375
  drag end at 417.5,370.5
  drag start at 763.375,180.8125
  drag end at 382.0625,211.6875
  wheel at 486.125,213.75 delta 0.0,36.0
  wheel at 489.125,217.75 delta 0.0,36.0
  wheel at 491.125,219.75 delta 0.0,36.0
  wheel at 497.125,208.75 delta 0.0,36.0
  wheel at 497.125,208.75 delta 0.0,-36.0
  wheel at 497.125,208.75 delta 0.0,-36.0
  wheel at 497.125,208.75 delta 0.0,-36.0
  wheel at 495.3125,208.75 delta 0.0,-36.0
  wheel at 494.4375,208.75 delta 0.0,-36.0
  wheel at 494.4375,208.75 delta 0.0,-36.0
  wheel at 492.4375,208.75 delta 0.0,-36.0
  wheel at 484.4375,214.75 delta 0.0,36.0
  wheel at 484.4375,214.75 delta 0.0,36.0
  wheel at 484.4375,214.75 delta 0.0,36.0
  wheel at 484.4375,214.75 delta 0.0,36.0
  wheel at 484.4375,214.75 delta 0.0,36.0
  wheel at 485.3125,214.75 delta 0.0,36.0
  wheel at 485.3125,214.75 delta 0.0,36.0
  wheel at 485.875,214.75 delta 0.0,36.0
  wheel at 486.8125,214.75 delta 0.0,36.0
  wheel at 487.8125,214.75 delta 0.0,36.0
  wheel at 487.8125,214.75 delta 0.0,-36.0
  wheel at 488.75,212.9375 delta 0.0,-36.0
  wheel at 488.75,212.9375 delta 0.0,-36.0
  wheel at 486.875,211.0625 delta 0.0,-36.0
  wheel at 486.875,211.0625 delta 0.0,-36.0
  wheel at 483.875,209.0625 delta 0.0,-36.0
  wheel at 482.875,206.0625 delta 0.0,-36.0
  wheel at 482.875,206.0625 delta 0.0,-36.0
  wheel at 482.875,206.0625 delta 0.0,-36.0
  wheel at 482.875,206.0625 delta 0.0,36.0
  wheel at 482.875,206.0625 delta 0.0,36.0
  wheel at 482.875,206.0625 delta 0.0,72.0
  wheel at 482.875,206.0625 delta 0.0,36.0
  wheel at 482.875,206.0625 delta 0.0,36.0
  wheel at 482.875,206.0625 delta 0.0,36.0
  wheel at 492.5,205.125 delta 0.0,-36.0
  wheel at 491.5,202.25 delta 0.0,-36.0
  wheel at 489.5,200.25 delta 0.0,-36.0
  wheel at 489.5,199.25 delta 0.0,-72.0
  wheel at 488.5,198.25 delta 0.0,-36.0
  wheel at 488.5,198.25 delta 0.0,-36.0
  wheel at 487.5,197.25 delta 0.0,36.0
  wheel at 487.5,197.25 delta 0.0,36.0
  wheel at 487.5,197.25 delta 0.0,36.0
  wheel at 487.5,197.25 delta 0.0,36.0
  wheel at 487.5,197.25 delta 0.0,36.0
  wheel at 487.5,197.25 delta 0.0,36.0
  wheel at 488.1875,197.875 delta 0.0,36.0
  wheel at 653.25,253.625 delta 0.0,36.0
  wheel at 693.4375,277.375 delta 0.0,36.0
  wheel at 693.4375,277.375 delta 0.0,36.0
  wheel at 708.3125,282.3125 delta 0.0,36.0
  wheel at 751.375,277.375 delta 0.0,-36.0
  wheel at 748.375,274.375 delta 0.0,-36.0
  wheel at 747.375,273.375 delta 0.0,-36.0
  wheel at 747.375,273.375 delta 0.0,-36.0
  wheel at 746.4375,272.4375 delta 0.0,-36.0
  wheel at 746.4375,272.4375 delta 0.0,-36.0
  wheel at 745.4375,271.4375 delta 0.0,-36.0
  wheel at 745.4375,271.4375 delta 0.0,-36.0
  wheel at 745.4375,271.4375 delta 0.0,-36.0
  wheel at 740.75,277.25 delta 0.0,36.0
  wheel at 740.75,277.25 delta 0.0,36.0
  wheel at 740.75,277.25 delta 0.0,36.0
  wheel at 740.75,277.25 delta 0.0,72.0
  wheel at 740.75,277.25 delta 0.0,36.0
  wheel at 739.8125,278.125 delta 0.0,36.0
  wheel at 736.8125,276.125 delta 0.0,-36.0
  wheel at 735.8125,275.125 delta 0.0,-36.0
  wheel at 735.8125,275.125 delta 0.0,-36.0
  wheel at 734.875,274.1875 delta 0.0,-36.0
  wheel at 734.875,274.1875 delta 0.0,36.0
  wheel at 734.875,274.1875 delta 0.0,36.0
  wheel at 736.0625,276.5625 delta 0.0,36.0
  wheel at 736.0625,276.5625 delta 0.0,72.0
  wheel at 736.9375,277.4375 delta 0.0,36.0
  wheel at 736.9375,277.4375 delta 0.0,72.0
  wheel at 738.9375,280.4375 delta 0.0,36.0
  wheel at 734.0625,260.75 delta 0.0,36.0
  wheel at 737.8125,265.4375 delta 0.0,36.0
  wheel at 739.8125,267.5 delta 0.0,108.0
  wheel at 740.8125,268.5 delta 0.0,36.0
  wheel at 740.8125,268.5 delta 0.0,72.0
  wheel at 736.8125,264.5 delta 0.0,36.0
  wheel at 731.8125,252.5 delta 0.0,36.0
  wheel at 729.0,251.5625 delta 0.0,36.0
  wheel at 729.9375,251.5625 delta 0.0,36.0
  wheel at 729.9375,251.5625 delta 0.0,108.0
  wheel at 730.875,252.5 delta 0.0,36.0
  wheel at 730.875,252.5 delta 0.0,72.0
  wheel at 731.875,253.5 delta 0.0,36.0
  drag start at 470.375,177.0
  drag end at 442.375,144.25
```

## raw.log (latest, `--raw`)

```
size 1280x720, frames 342
replace_image us: p50 1247 p95 1571 max 2378
turn (draw, present, poll) us: p50 11302 p95 11963
events: moves 194, moves while held 89, downs 4, ups 4, wheels 66, drag starts 0, drag moves 0, drag ends 0
  wheel at 353.25,340.8125 delta 0.0,36.0
  wheel at 353.25,340.8125 delta 0.0,36.0
  wheel at 351.0625,344.125 delta 0.0,36.0
  wheel at 351.0625,344.125 delta 0.0,36.0
  wheel at 350.0625,346.125 delta 0.0,36.0
  wheel at 347.0625,353.125 delta 0.0,36.0
  wheel at 347.0625,353.125 delta 0.0,-36.0
  wheel at 397.0,378.1875 delta 0.0,36.0
  wheel at 397.0,378.1875 delta 0.0,72.0
  wheel at 398.0,382.3125 delta 0.0,36.0
  wheel at 405.125,392.5 delta 0.0,-36.0
  wheel at 405.125,392.5 delta 0.0,-36.0
  wheel at 405.125,392.5 delta 0.0,-36.0
  wheel at 405.125,392.5 delta 0.0,-36.0
  wheel at 405.125,392.5 delta 0.0,-36.0
  wheel at 405.125,392.5 delta 0.0,-36.0
  wheel at 405.125,392.5 delta 0.0,-72.0
  wheel at 411.1875,400.375 delta 0.0,36.0
  wheel at 411.1875,400.375 delta 0.0,36.0
  wheel at 412.1875,403.375 delta 0.0,36.0
  wheel at 415.625,413.5625 delta 0.0,36.0
  wheel at 418.0625,418.5 delta 0.0,36.0
  wheel at 422.5,429.4375 delta 0.0,-36.0
  wheel at 422.5,430.375 delta 0.0,-36.0
  wheel at 422.5,430.375 delta 0.0,-36.0
  wheel at 422.5,430.375 delta 0.0,-36.0
  wheel at 422.5,430.375 delta 0.0,-36.0
  wheel at 422.5,430.375 delta 0.0,-36.0
  wheel at 422.5,430.375 delta 0.0,36.0
  wheel at 422.5,430.375 delta 0.0,36.0
  wheel at 422.5,430.375 delta 0.0,36.0
  wheel at 422.5,430.375 delta 0.0,36.0
  wheel at 422.5,430.375 delta 0.0,72.0
  wheel at 422.5,430.375 delta 0.0,36.0
  wheel at 422.5,430.875 delta 0.0,-36.0
  wheel at 422.5,430.875 delta 0.0,-36.0
  wheel at 422.5,430.875 delta 0.0,-36.0
  wheel at 422.5,430.875 delta 0.0,-36.0
  wheel at 422.5,430.875 delta 0.0,-36.0
  wheel at 422.5,430.875 delta 0.0,-36.0
  wheel at 422.5,430.875 delta 0.0,36.0
  wheel at 422.5,430.875 delta 0.0,36.0
  wheel at 422.5,430.875 delta 0.0,36.0
  wheel at 422.5,430.875 delta 0.0,36.0
  wheel at 428.3125,439.125 delta 0.0,-36.0
  wheel at 435.5625,442.1875 delta 0.0,-36.0
  wheel at 446.3125,442.1875 delta 0.0,-36.0
  wheel at 447.3125,442.1875 delta 0.0,-36.0
  wheel at 447.3125,442.1875 delta 0.0,-36.0
  wheel at 457.5625,433.0 delta 0.0,36.0
  wheel at 457.5625,433.0 delta 0.0,36.0
  wheel at 457.5625,433.0 delta 0.0,36.0
  wheel at 457.5625,433.0 delta 0.0,36.0
  wheel at 457.5625,433.0 delta 0.0,36.0
  wheel at 470.1875,423.8125 delta 0.0,36.0
  wheel at 470.1875,423.8125 delta 0.0,36.0
  wheel at 470.1875,423.8125 delta 0.0,36.0
  wheel at 470.1875,423.8125 delta 0.0,108.0
  wheel at 470.1875,423.8125 delta 0.0,36.0
  wheel at 493.875,413.5 delta 0.0,36.0
  wheel at 499.0625,407.25 delta 0.0,36.0
  wheel at 499.0625,407.25 delta 0.0,36.0
  wheel at 499.0625,407.25 delta 0.0,72.0
  wheel at 499.0625,407.25 delta 0.0,36.0
  wheel at 499.0625,407.25 delta 0.0,72.0
  wheel at 499.0625,407.25 delta 0.0,36.0
  down at 270.5625,65.25
  up at 110.1875,339.375
  down at 253.5,299.125
  up at 751.9375,391.4375
  down at 787.375,309.9375
  up at 658.3125,380.875
  down at 521.3125,390.5625
  up at 518.3125,391.5625
```
