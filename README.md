# blood-neurons

A neuron explorer for open-weight language models, written in [Blood](https://github.com/anomalyco/blood). It draws the MLP neurons of a model as a map that you can search and pick from, and shows what each neuron reads, writes and links to. The same app runs natively (`apps/native`) and in the browser (`apps/web`). It reads a chunked pack built by `apps/packer`, so viewing a model needs no GPU and no weights. This is milestone 1 of the [design](docs/superpowers/specs/2026-12-26-neuron-explorer-design.md): one model, Qwen3.5-4B. Live inference, steering and the agent panel are not built.

[CI pipelines](https://tangled.org/novusedge.tngl.sh/blood-neurons/pipelines) run on Tangled, which is the primary repository. [GitHub](https://github.com/NovusEdge/blood-neurons) is a mirror.

## Build

You need Linux x86_64, Blood 0.0.24, wgpu-native 29.0.1.1, uv, bun, clang, lld and the Wayland, XCB, xkbcommon, FreeType, HarfBuzz and Fontconfig headers. `sandbox/toolchain.sh` installs the first four at pinned checksums (run it as root), and `sandbox/Dockerfile` lists the system packages.

```sh
sh scripts/check.sh                                             # the CI gate
sh scripts/native-build.sh nx.native.main out/native/nx-native  # native app
out/native/nx-native --pack specs/fixtures/pack/tiny_zstd --hud
sh scripts/web-build.sh                                         # site in out/web
sh scripts/web-serve.sh                                         # serves it on :8080 with caddy
```

## Data

Model datasets and packs are not in the repository. `specs/fixtures/` holds a tiny 16-neuron pack for tests and trying the app. The file formats are in `specs/`.

## Licence

The code is [Apache-2.0](LICENSE). Third-party code and data keep their own licences, listed in [NOTICE](NOTICE). The data comes from the [Qwen3.5-4B neuron catalog](https://huggingface.co/datasets/bubskee/qwen3.5-4b-neuron-catalog) (bubskee), the [neuron-explorer](https://github.com/lyramakesmusic/neuron-explorer) caches (lyramakesmusic) and the Qwen3.5-4B tokenizer.
