#!/bin/sh
# Download the importer's inputs, at pinned revisions, into $1 (default /data/src). Runs in the sandbox.
# scripts/data/SOURCES holds the expected SHA-256 of every file; a file that hashes differently stops the run.
set -eu
cd "$(dirname "$0")/../.."
dest="${1:-/data/src}"
sources="$PWD/scripts/data/SOURCES"

# The catalog tag v0.1-1024docs-behavioral resolved to this commit on 2026-12-26; a commit cannot move.
catalog_rev=30257a4b4200d851bcabc74343076488e67c3aea
catalog_url="https://huggingface.co/datasets/bubskee/qwen3.5-4b-neuron-catalog/resolve/$catalog_rev"
upstream_rev=7ec363d2d9686802a1b4aa7c6d8a2627b1759159
upstream_url="https://raw.githubusercontent.com/lyramakesmusic/neuron-explorer/$upstream_rev"

# Downloads land on local disk first: /data is mountpoint-s3, where a partial file cannot be resumed or rewritten.
staging="${NX_STAGING:-/work/fetch}"
mkdir -p "$staging" "$dest"
new_sources="$staging/SOURCES"
: > "$new_sources"

fetch() {
    path="$1" url="$2"
    target="$dest/$path"
    if [ ! -f "$target" ]; then
        curl -sSfL --retry 5 --retry-all-errors -o "$staging/file" "$url"
        mkdir -p "$(dirname "$target")"
        cp "$staging/file" "$target"
        rm "$staging/file"
    fi
    got=$(sha256sum "$target" | cut -d' ' -f1)
    want=$(awk -v p="$path" '$2 == p { print $1 }' "$sources" 2>/dev/null || true)
    if [ -n "$want" ] && [ "$got" != "$want" ]; then
        echo "$path: sha256 $got differs from the pinned $want" >&2
        exit 1
    fi
    printf '%s  %s  %s\n' "$got" "$path" "$url" >> "$new_sources"
}

layer=0
while [ "$layer" -lt 32 ]; do
    shard=$(printf 'data/full/L%02d.parquet' "$layer")
    fetch "catalog/$shard" "$catalog_url/$shard"
    layer=$((layer + 1))
done
for file in vocabulary.json schema.json SHA256SUMS LICENSE NOTICE; do
    fetch "catalog/$file" "$catalog_url/$file"
done
for name in layout_writes steer_index connections lens_index s_index r_index jpp_index act_scale; do
    fetch "upstream/cache/$name.npz" "$upstream_url/explorer/cache/$name.npz"
done
fetch upstream/cache/vocab.json "$upstream_url/explorer/cache/vocab.json"
fetch upstream/LICENSE "$upstream_url/LICENSE"

# The catalog's own checksums, over the files fetched above.
(
    cd "$dest/catalog"
    awk '$2 ~ /^(data\/full\/L[0-9]+\.parquet|vocabulary\.json|schema\.json|LICENSE|NOTICE)$/' SHA256SUMS > "$staging/catalog.sums"
    test "$(wc -l < "$staging/catalog.sums")" -eq 36
    sha256sum --quiet -c "$staging/catalog.sums"
)
echo "catalog checksums OK"
cp "$new_sources" "$sources"
du -sh "$dest"
