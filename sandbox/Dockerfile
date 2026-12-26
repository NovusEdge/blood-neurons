FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git rsync xz-utils unzip jq \
      clang-19 lld-19 llvm-19 libc6-dev \
      libvulkan1 mesa-vulkan-drivers vulkan-tools \
      libwayland-dev libxcb1-dev libxkbcommon-dev libfreetype-dev libharfbuzz-dev libfontconfig-dev \
      ffmpeg caddy python3 \
    && ln -sf /usr/bin/clang-19 /usr/local/bin/clang && ln -sf /usr/bin/wasm-ld-19 /usr/local/bin/wasm-ld \
    && rm -rf /var/lib/apt/lists/*

# Blood 0.0.23, manual archive install from skills/blood/SKILL.md.
ENV BLOOD_URL=https://github.com/anomalyco/blood/releases/download/v0.0.23/blood-0.0.23-linux-x86_64.tar.gz
ENV BLOOD_SHA256=22bc7b4896607dfc0d69dab91db54416b94367b81646e77d12054f682866ec9a
RUN set -eu; cd /tmp; curl -fsSL "$BLOOD_URL" -o a.tgz; echo "$BLOOD_SHA256  a.tgz" | sha256sum -c -; \
    mkdir -p /opt/blood; tar -xzf a.tgz -C /opt/blood; \
    test -x /opt/blood/blood && test -s /opt/blood/std-store/sysroot.k2; rm a.tgz

# wgpu-native v29.0.1.1, needed by pkg/ui on Linux.
ENV WGPU_URL=https://github.com/gfx-rs/wgpu-native/releases/download/v29.0.1.1/wgpu-linux-x86_64-release.zip
ENV WGPU_SHA256=95a4d90c071005a98d03eab348beaa6b07e16eb00d1dcdb9f8348f75eb97ec5a
RUN set -eu; cd /tmp; curl -fsSL "$WGPU_URL" -o w.zip; echo "$WGPU_SHA256  w.zip" | sha256sum -c -; \
    mkdir -p /opt/wgpu-native; unzip -q w.zip -d /opt/wgpu-native; rm w.zip

# uv 0.14.0
ENV UV_URL=https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-unknown-linux-gnu.tar.gz
ENV UV_SHA256=5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9
RUN set -eu; cd /tmp; curl -fsSL "$UV_URL" -o uv.tgz; echo "$UV_SHA256  uv.tgz" | sha256sum -c -; \
    tar -xzf uv.tgz -C /usr/local/bin --strip-components=1; rm uv.tgz

# bun 1.5.0
ENV BUN_URL=https://github.com/oven-sh/bun/releases/download/bun-v1.5.0/bun-linux-x64.zip
ENV BUN_SHA256=a88270d43012c3dd0bf41f1977af753851c383b179c889ae1dba822c43533b8e
RUN set -eu; cd /tmp; curl -fsSL "$BUN_URL" -o bun.zip; echo "$BUN_SHA256  bun.zip" | sha256sum -c -; \
    unzip -q bun.zip; install bun-linux-x64/bun /usr/local/bin/bun; rm -rf bun.zip bun-linux-x64

ENV PATH=/opt/blood:$PATH
ENV VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json
ENV XDG_RUNTIME_DIR=/tmp
# `sh -l` resets PATH from /etc/profile.
RUN printf 'export PATH=/opt/blood:$PATH\n' > /etc/profile.d/blood.sh
COPY wgpu-cc /usr/local/bin/wgpu-cc
RUN chmod +x /usr/local/bin/wgpu-cc && mkdir -p /work
WORKDIR /work
