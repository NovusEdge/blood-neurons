# Take format, `nx.take` version 1

A take is a UTF-8 JSON script of app commands, played at a fixed frame step. It drives golden frames and video renders. The reference reader is `parse_take` and `step_take` in `pkg/app/replay.blood`.

```json
{"format": "nx.take", "version": 1, "pack": "specs/fixtures/pack/tiny_zstd",
 "size": [320, 180], "fps": 30, "frames": 90,
 "steps": [{"frame": 0, "cmd": {"OpenPack": {"url": "pack://tiny"}}}]}
```

| Member | Type | Meaning |
|---|---|---|
| `format` | string | `"nx.take"` |
| `version` | int | 1 |
| `pack` | string | URL or path the host reads the pack from. The host answers requests for the `OpenPack` URL from here |
| `size` | [int, int] | output width and height |
| `fps` | int, above 0 | playback rate of the rendered video. It does not change what a frame contains |
| `frames` | int | number of frames, numbered from 0 |
| `steps` | array | `{"frame": int, "cmd": command}`, sorted by `frame`, each `frame` below `frames` |

Steps on the same frame apply in the order written. No other members are allowed.

## One frame

1. Apply the commands of the frame.
2. Settle I/O: answer every pending request, including the requests those answers cause.
3. Run one `Tick`, which advances a camera flight.

Real time does not enter a take, and no frame depends on how long a load took. A `Tick` can queue new requests; they are answered in step 2 of the next frame.

A command that needs a pack is rejected in the same frame as its `OpenPack`, because the pack loads in step 2. Put it on a later frame.

`Orbit`, `Zoom`, `Pan` and `SetCamera` cancel a flight. A flight takes about 50 frames to settle.

## Commands

A command is an object with one member: the variant name, with an object of its fields. Every field is required and no other field is allowed. The agent panel uses the same JSON.

| Command | Fields |
|---|---|
| `OpenPack` | `url`: string |
| `Resize` | `w`, `h`: uint32 |
| `SetCamera` | `cam`: `{"target": {"x", "y", "z"}, "distance", "yaw", "pitch", "fov_deg"}`, all numbers |
| `Orbit` | `dyaw`, `dpitch`: number, radians |
| `Zoom` | `factor`: number |
| `SetLook` | `size`: number, sphere radius in neuron spacings; `min_px`: integer; `floor`, `shading`: number; `style`: `"Sphere"`, `"Glow"` or `"Flat"`; optional `lod`: boolean, far layers as images; optional `max_points`: integer, most neurons drawn one by one |
| `ResetLook` | none |
| `Pan` | `dx`, `dy`: number, view heights the picture moves right and down |
| `FlyToLayer` | `layer`: uint32 |
| `FlyToNeuron` | `id`: uint32 |
| `Home`, `ClearSearch`, `RunRecordedRead` | none: `{"Home": {}}` |
| `Hover`, `Select` | `id`: uint32 or `null` |
| `PointerAt` | `x`, `y`: number |
| `SetLens` | `lens`: uint32 |
| `SetMode` | `mode`: `"Plain"` or `"Supported"` |
| `Search` | `query`: string |
| `ConnectRecorded` | `url`: string |

A number field is a float32. A value outside the float32 range is refused. Writers print the float32 widened to float64, so it reads back bit for bit.

A refused command or take reports a path, for example `steps[2].cmd.Zoom.factor`.
