ARG FRAMEWORK_IMAGE=wasm-game-framework:0.9.6
FROM ${FRAMEWORK_IMAGE}
ARG GAME_VARIANT=suite
COPY web/game-adapter.js web/lith-browser.mjs web/wasm-game.json web/wasm-game-data.json web/data-validator.mjs web/icon.svg /opt/game-site/
COPY web/nolf2_engine.js web/nolf2_engine.wasm web/libobject.so /opt/game-site/
ENV WASM_GAME_VARIANT=${GAME_VARIANT}
