#!/bin/sh
# BLOOD_CC for programs that take `ui` as a `source: .Blood` dep. Blood 0.0.23 compiles an external
# package's C with `-fno-gnu-inline-asm`, and pkg/ui/linux records its libraries with `__asm__`
# (UI_LINUX_DEP_LIB), so the flag is flipped. It cannot be appended: sources follow a `--`.
for arg in "$@"; do
  shift
  if [ "$arg" = -fno-gnu-inline-asm ]; then arg=-fgnu-inline-asm; fi
  set -- "$@" "$arg"
done
exec clang "$@"
