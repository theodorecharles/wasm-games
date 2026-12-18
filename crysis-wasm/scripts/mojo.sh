#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
umask 077
if test -x .work/sdk/emscripten/emcc; then
  export EM_CONFIG="$PWD/.work/sdk/.emscripten" PATH="$PWD/.work/sdk/emscripten:$PATH"
fi
rev=d4b40d87737d770fd62f256f9e718a65d223504f
src="$PWD/.work/deps/mojo"
out="$PWD/.work/mojo"
mkdir -p "$out"
if ! test -d "$src/.git"; then
  git init -q "$src"
  git -C "$src" fetch --depth 1 https://github.com/icculus/mojoshader.git "$rev"
  git -C "$src" checkout -q --detach FETCH_HEAD
fi
test "$(git -C "$src" rev-parse HEAD)" = "$rev"
git -C "$src" diff --quiet HEAD --
cp "$src/LICENSE.txt" "$out/LICENSE.txt"
cd "$src"
flags=(-pthread -std=gnu11 -O2 -DMOJOSHADER_NO_VERSION_INCLUDE -DMOJOSHADER_FLIP_RENDERTARGET -DMOJOSHADER_DEPTH_CLIPPING -DSUPPORT_PROFILE_HLSL=0
  -DSUPPORT_PROFILE_SPIRV=0 -DSUPPORT_PROFILE_GLSPIRV=0 -DSUPPORT_PROFILE_METAL=0 -DSUPPORT_PROFILE_ARB1=0
  -DSUPPORT_PROFILE_ARB1_NV=0 -DSUPPORT_PROFILE_BYTECODE=0 -I.)
pids=()
for f in mojoshader.c mojoshader_common.c mojoshader_opengl.c profiles/mojoshader_profile_{common,d3d,glsl}.c;do
  emcc "${flags[@]}" -c "$f" -o "$out/$(basename "$f").o" &
  pids+=("$!")
done
for pid in "${pids[@]}";do wait "$pid"; done
emar rcs "$out/mojo.a" "$out"/*.c.o
