#!/usr/bin/env bash
# Build only the HLSL compiler and reflection library. Vulkan is not required.
set -eu
cd "$(dirname "$0")/.."
umask 077
if test -x .work/sdk/emscripten/emcc;then
  export EM_CONFIG="$PWD/.work/sdk/.emscripten" PATH="$PWD/.work/sdk/emscripten:$PATH"
fi
mkdir -p .work/deps .work/vkd
out="$PWD/.work/vkd"
cd .work/deps
version=1.17
archive="vkd3d-$version.tar.xz"
if ! test -f "$archive";then
  curl -fsSL "https://dl.winehq.org/vkd3d/source/$archive" -o "$archive.tmp"
  mv "$archive.tmp" "$archive"
fi
echo "bc61cb9e84d5045cbcaffbdd707940d399d8bf62874663dfe5809a0bfb87e9b6  $archive" |sha256sum -c -
if ! test -d "vkd3d-$version";then bsdtar -xf "$archive";fi
rev=2a611a970fdbc41ac2e3e328802aed9985352dca
if ! test -d spirv/.git;then
  git clone -q --depth 1 --branch vulkan-sdk-1.4.321.0 https://github.com/KhronosGroup/SPIRV-Headers.git spirv
fi
test "$(git -C spirv rev-parse HEAD)" = "$rev"
git -C spirv diff --quiet HEAD --
cd vkd3d-$version
cp COPYING "$out/COPYING"
cat > "$out/config.h" <<'EOF'
#define PACKAGE_VERSION "1.17"
#define HAVE_SPIRV_UNIFIED1_GLSL_STD_450_H 1
#define HAVE_SPIRV_UNIFIED1_SPIRV_H 1
#define HAVE_ATOMIC_EXCHANGE_N 1
#define HAVE_SYNC_ADD_AND_FETCH 1
#define HAVE_SYNC_BOOL_COMPARE_AND_SWAP 1
#define HAVE_BUILTIN_EXPECT 1
#define HAVE_PTHREAD_H 1
#define HAVE_UNISTD_H 1
#define HAVE_STRINGS_H 1
#define HAVE_STRCASECMP 1
#define HAVE_STRNCASECMP 1
#define HAVE_GETOPT_H 1
EOF
echo '#define VKD3D_VCS_ID ""' > "$out/vkd3d_version.h"
for n in preproc hlsl; do
  bison -d -o "$out/$n.tab.c" "libs/vkd3d-shader/$n.y"
  flex -o "$out/$n.yy.c" "libs/vkd3d-shader/$n.l"
done
flags=(-pthread -std=gnu11 -O1 -DLIBVKD3D_SHADER_SOURCE -I"$out" -Iinclude -Iinclude/private -Ilibs/vkd3d-shader -I../spirv/include)
pids=()
for f in "$out"/*.c libs/vkd3d-common/{debug,memory,utf8}.c libs/vkd3d-shader/*.c;do
  emcc "${flags[@]}" -c "$f" -o "$out/$(basename "$f").o" &
  pids+=("$!")
done
failed=0
for pid in "${pids[@]}";do wait "$pid" || failed=1; done
if test "$failed" = 1;then exit 1;fi
emar rcs "$out/vkd.a" "$out"/*.c.o
