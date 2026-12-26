FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git rsync xz-utils unzip jq \
      clang-19 lld-19 llvm-19 libc6-dev \
      libvulkan1 mesa-vulkan-drivers vulkan-tools \
      libwayland-dev libxcb1-dev libxkbcommon-dev libfreetype-dev libharfbuzz-dev libfontconfig-dev \
      ffmpeg caddy python3 \
      at-spi2-common fonts-freefont-ttf fonts-ipafont-gothic fonts-liberation fonts-noto-color-emoji \
      fonts-tlwg-loma-otf fonts-unifont fonts-wqy-zenhei libatk-bridge2.0-0t64 libatk1.0-0t64 libatspi2.0-0t64 \
      libavahi-client3 libavahi-common-data libavahi-common3 libcups2t64 libfontenc1 libice6 libsm6 libunwind8 \
      libxaw7 libxcomposite1 libxdamage1 libxfont2 libxkbfile1 libxmu6 libxmuu1 libxpm4 libxt6t64 x11-xkb-utils \
      xauth xfonts-cyrillic xfonts-encodings xfonts-scalable xfonts-utils xserver-common xvfb \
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
# Blood refuses an external package's include outside its root unless it is a system directory.
RUN cp -r /opt/wgpu-native/include/webgpu /usr/local/include/ \
    && cp /opt/wgpu-native/lib/libwgpu_native.so /usr/local/lib/ && ldconfig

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
COPY native-cc.sh /usr/local/bin/nx-cc
RUN chmod +x /usr/local/bin/wgpu-cc /usr/local/bin/nx-cc && mkdir -p /work
WORKDIR /work
