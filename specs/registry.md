# Model registry, `nx.registry` version 1

The registry is one JSON file that lists the packs an app can open. `pkg/app/registry.blood` (`parse_registry`) reads it. From milestone 4 it is a public contract.

```json
{"format": "nx.registry", "version": 1, "models": [
  {"name": "Qwen3.5-4B", "variant": "bf16", "descriptor_hash": "<64 hex>",
   "neurons": 294912, "pack": "qwen3.5-4b/bf16/"}
]}
```

## Members

| Member | Type | Meaning |
|---|---|---|
| `format` | str | `"nx.registry"` |
| `version` | int | 1 |
| `models` | array | model entries, in the order the model picker shows them; may be empty |

Each entry of `models`:

| Member | Type | Meaning |
|---|---|---|
| `name` | str | display name |
| `variant` | str | weight variant, such as `bf16` |
| `descriptor_hash` | str | the pack manifest's `descriptor_hash`: 64 lowercase hex characters |
| `neurons` | int | neuron count, 1 to the reader's cap (9,000,000) |
| `pack` | str | URL of the pack directory (the one holding `manifest.json`), relative to the registry's URL |

## Resolving `pack`

The pack URL is the registry URL up to and including its last `/`, followed by `pack`. A query or fragment on the registry URL is dropped first. A registry URL with no `/` gives `pack` unchanged.

`pack` is rejected when it is empty, starts with `/`, has a `.` or `..` path segment, or contains a space, a control character, `:`, `\`, `%`, `?` or `#`. A registry therefore points only below its own directory.

## Reader rules

A reader rejects the whole file when it is not valid JSON, when `format` differs, when `version` is not 1 (a higher version is reported as "needs a newer app"), when a member is missing or has the wrong type, or when any entry breaks a rule above. Members not listed here are ignored.
