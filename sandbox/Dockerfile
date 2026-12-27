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

COPY toolchain.sh /tmp/toolchain.sh
RUN sh /tmp/toolchain.sh && rm /tmp/toolchain.sh

ENV PATH=/opt/blood:$PATH
ENV VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json
ENV XDG_RUNTIME_DIR=/tmp
# `sh -l` resets PATH from /etc/profile.
RUN printf 'export PATH=/opt/blood:$PATH\n' > /etc/profile.d/blood.sh
COPY wgpu-cc /usr/local/bin/wgpu-cc
RUN chmod +x /usr/local/bin/wgpu-cc && mkdir -p /work
WORKDIR /work
