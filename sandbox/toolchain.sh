#!/bin/sh
# Pinned toolchain, installed as root by both sandbox/Dockerfile and .tangled/workflows/check.yml.
# It lives here because the Docker build context is this directory.
set -eu
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"

# fetch <url> <sha256> <file>
fetch() {
  curl -fsSL --retry 3 "$1" -o "$3"
  echo "$2  $3" | sha256sum -c -
}

# Blood 0.0.24, manual archive install from skills/blood/SKILL.md.
fetch https://github.com/anomalyco/blood/releases/download/v0.0.24/blood-0.0.24-linux-x86_64.tar.gz \
  e17a873659d8efbc8b772a50fdfda5d4caa34918f03d69b7bbc519028aceda94 blood.tgz
mkdir -p /opt/blood
tar -xzf blood.tgz -C /opt/blood
test -x /opt/blood/blood && test -s /opt/blood/std-store/sysroot.k2

# wgpu-native v29.0.1.1, needed by pkg/ui on Linux.
fetch https://github.com/gfx-rs/wgpu-native/releases/download/v29.0.1.1/wgpu-linux-x86_64-release.zip \
  95a4d90c071005a98d03eab348beaa6b07e16eb00d1dcdb9f8348f75eb97ec5a wgpu.zip
mkdir -p /opt/wgpu-native
unzip -qo wgpu.zip -d /opt/wgpu-native
# Blood refuses an external package's include outside its root unless it is a system directory.
mkdir -p /usr/local/include/webgpu
cp /opt/wgpu-native/include/webgpu/* /usr/local/include/webgpu/
cp /opt/wgpu-native/lib/libwgpu_native.so /usr/local/lib/
# Ubuntu searches /usr/local/lib already; AlmaLinux does not.
echo /usr/local/lib > /etc/ld.so.conf.d/usr-local.conf
ldconfig

# uv 0.14.0
fetch https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-unknown-linux-gnu.tar.gz \
  5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9 uv.tgz
tar -xzf uv.tgz -C /usr/local/bin --strip-components=1

# bun 1.5.0
fetch https://github.com/oven-sh/bun/releases/download/bun-v1.5.0/bun-linux-x64.zip \
  a88270d43012c3dd0bf41f1977af753851c383b179c889ae1dba822c43533b8e bun.zip
unzip -q bun.zip
install bun-linux-x64/bun /usr/local/bin/bun
