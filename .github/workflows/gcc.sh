#!/usr/bin/env bash
# Build arm-none-eabi GCC (newlib-nano, Cortex-M3) with crosstool-ng.
# GCC_VERSION must be a release bundled with the pinned crosstool-ng (one per major: packages/gcc/<version>).
set -euo pipefail
: "${GCC_VERSION:?GCC_VERSION is required}"
ctng=1.29.0
ctng_sha256=1e0c5efcf2af674993b74a1783fe78727c8d34b500ebab07eb1bb0a45c8fcc87
root="$GITHUB_WORKSPACE/build/toolchains"
mkdir -p "$root/downloads" "$root/ctng-source" "$root/ctng-build"
curl -fL --retry 3 "https://github.com/crosstool-ng/crosstool-ng/releases/download/crosstool-ng-$ctng/crosstool-ng-$ctng.tar.xz" -o "$root/downloads/ctng.tar.xz"
echo "$ctng_sha256  $root/downloads/ctng.tar.xz" | sha256sum -c -
tar -xJf "$root/downloads/ctng.tar.xz" -C "$root/ctng-source" --strip-components=1
if [ ! -d "$root/ctng-source/packages/gcc/$GCC_VERSION" ]; then
  echo "GCC $GCC_VERSION is not available in crosstool-ng $ctng; available: $(ls "$root/ctng-source/packages/gcc" | sort -V | tr '\n' ' ')" >&2
  exit 1
fi
cd "$root/ctng-build"
"$root/ctng-source/configure" --prefix="$root/ctng"
make -j2
make install
mkdir -p "$root/gcc-build"
cd "$root/gcc-build"
"$root/ctng/bin/ct-ng" arm-unknown-eabi
python - <<'PY'
from pathlib import Path
import os
import re
p = Path('.config')
s = p.read_text()
values = {
    'CT_PREFIX_DIR': '"' + os.environ['GITHUB_WORKSPACE'] + '/build/toolchains/gcc"',
    'CT_TARGET_VENDOR': '"none"',
    'CT_ARCH_CPU': '"cortex-m3"',
    'CT_ARCH_TUNE': '"cortex-m3"',
    'CT_PARALLEL_JOBS': '2',
    'CT_MULTILIB': 'n',
    'CT_COMP_LIBS_PICOLIBC': 'n',
    # crosstool-ng names the version choice by GCC major only (config/versions/gcc.in: GCC_V_16 -> "16.2.0").
    'CT_GCC_V_' + os.environ['GCC_VERSION'].split('.')[0]: 'y',
}
s = re.sub(r'(?m)^(?:CT_GCC_V_\w+=.*|# CT_GCC_V_\w+ is not set)\n?', '', s)
for k, v in values.items():
    s = re.sub(r'(?m)^(?:' + k + r'=.*|# ' + k + r' is not set)\n?', '', s)
    s += k + '=' + v + '\n'
p.write_text(s)
PY
"$root/ctng/bin/ct-ng" olddefconfig
grep -qx "CT_GCC_VERSION=\"$GCC_VERSION\"" .config
nice -n 19 "$root/ctng/bin/ct-ng" build
"$root/gcc/bin/arm-none-eabi-gcc" --version
"$root/gcc/bin/arm-none-eabi-gcc" -dumpfullversion | grep -x "$GCC_VERSION"
