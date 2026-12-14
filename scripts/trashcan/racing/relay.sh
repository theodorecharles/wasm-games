#!/bin/sh
# Start from the prepared release directory. The router forwards only the Link path.
set -eu
release=$(basename "$PWD")
case "$release" in public-[0-9]*) ;; *) exit 1 ;; esac
test "$PWD" = "$HOME/.local/state/windows96-releases/$release"
test -e router/preflight.json
test -e relay/start.cjs
test -e relay/node_modules/ws/package.json
name="windows96-$release-moto-link"
image=$(docker inspect -f '{{.Image}}' "${W96_ROOMS_CONTAINER:?provide the desktop rooms container name}")
docker run --detach --network host --entrypoint node --read-only --user=1000:1000 \
    --cap-drop=ALL --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,noexec,size=16m,mode=1777 \
    --memory=192m --pids-limit=64 --log-opt=max-size=5m --log-opt=max-file=2 \
    --mount "type=bind,src=$PWD/relay,dst=/relay,readonly" --restart=unless-stopped \
    --name "$name" "$image" /relay/start.cjs
sleep 1
node relay/check.cjs ws://127.0.0.1:33463/
