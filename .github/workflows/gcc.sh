#!/usr/bin/env bash
set -euo pipefail
root="$GITHUB_WORKSPACE/build/toolchains"
mkdir -p "$root/downloads" "$root/ctng-source" "$root/ctng-build"
curl -fL --retry 3 https://github.com/crosstool-ng/crosstool-ng/releases/download/crosstool-ng-1.29.0/crosstool-ng-1.29.0.tar.xz -o "$root/downloads/ctng.tar.xz"
echo "1e0c5efcf2af674993b74a1783fe78727c8d34b500ebab07eb1bb0a45c8fcc87  $root/downloads/ctng.tar.xz" | sha256sum -c -
tar -xJf "$root/downloads/ctng.tar.xz" -C "$root/ctng-source" --strip-components=1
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
    'CT_PREFIX_DIR': '"' + os.environ['GITHUB_WORKSPACE'] + '/build/toolchains/gcc16"',
    'CT_TARGET_VENDOR': '"none"',
    'CT_ARCH_CPU': '"cortex-m3"',
    'CT_ARCH_TUNE': '"cortex-m3"',
    'CT_PARALLEL_JOBS': '2',
    'CT_MULTILIB': 'n',
    'CT_COMP_LIBS_PICOLIBC': 'n',
    'CT_GCC_V_16_2': 'y',
}
for k, v in values.items():
    s = re.sub(r'(?m)^(?:' + k + r'=.*|# ' + k + r' is not set)\n?', '', s)
    s += k + '=' + v + '\n'
p.write_text(s)
PY
"$root/ctng/bin/ct-ng" olddefconfig
grep -q '^CT_GCC_VERSION="16.2.0"' .config
nice -n 19 "$root/ctng/bin/ct-ng" build
"$root/gcc16/bin/arm-none-eabi-gcc" --version
"$root/gcc16/bin/arm-none-eabi-gcc" -dumpfullversion | grep -x '16.2.0'
