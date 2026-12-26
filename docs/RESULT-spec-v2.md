# Spec v2 result (2026-12-26)

The design spec is in `docs/superpowers/specs/2026-12-26-neuron-explorer-design.md`, written from `docs/brainstorm-decisions.md` (binding) and the two Fable reviews. Nothing is built or measured.

## What it contains

- End goal and ten success criteria, each tied to the milestone that shows it.
- Constraints table: both caps, configurable limits, quantization, BYO GPU, efficiency, platforms, all-Blood UI, Python only box side, no own engine, no local Blood mapper, each with its source. Blood facts behind the design.
- Architecture: the 7 components plus box agent, registry, model descriptor, platform layer (JS bridge), command layer, conformance kit, recorded engine, overlay store, in one table (language, where it runs, reads, writes).
- Contracts: descriptor fields and mismatch rule; engine API (`hello`, `read`, `write`, `generate`, site vocabulary, transport separation); canonical tables, formats, sharding and provenance; three-tier pack and what its byte-level spec must define; overlay store. M0 writes the exact encodings.
- Data flow A/B/C, failure handling, security, testing, reference figures (estimates marked with source), agent panel.
- Roadmap M0-M7 with work, demonstrable exit and dependencies; ordering only.
- Open questions: the five owner items (web scope, neuron-cap default, config file, quantization formats, variants per model) and 19 undecided review items.

## Choices made while writing (check these)

- M1 data: the catalog has no layout, steer lens or links, so M1 takes those from upstream neuron-explorer caches, with links restricted to the window; the mapper (M4) and sweeps (M5) replace them.
- The command layer is built from M1, since the UI and the replay script both use it.
- Initial engine site names and the conformance metrics come from the Fable review; threshold values are left to M2.

## Self-review

Checked for em dashes, scope-cut labels, placeholders and contradictions with the decisions file. Fixed: the box launcher's language (CLI language not decided), M1's work list kept to the owner's wording, reasons added for no local mapper and no React.

## Other changes

- `docs/spec.md` has a superseded note at the top.
- Docket: 9 decisions and 5 open questions recorded. The old v1-scope decision is superseded as reversed; the npz-conversion decision is superseded by the Arrow canonical-data decision.
