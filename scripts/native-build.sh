#!/bin/sh
# Build a native `ui` program in the sandbox: native-build.sh <entry> <out-binary>.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
entry="$1"
out="$2"
# Blood refuses an external package's include outside its root unless it is a system directory, so
# the image's /opt/wgpu-native has to be installed where clang searches by default.
if [ ! -e /usr/include/webgpu/wgpu.h ] && [ ! -e /usr/local/include/webgpu/wgpu.h ]; then
  cp -r /opt/wgpu-native/include/webgpu /usr/local/include/
  cp /opt/wgpu-native/lib/libwgpu_native.so /usr/local/lib/
  ldconfig
fi
mkdir -p "$(dirname "$out")"
BLOOD_CC="$here/native-cc.sh" blood build "$entry" --release -o "$out"
