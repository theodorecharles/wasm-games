cmake_minimum_required(VERSION 3.20)
project(OpenMM2City LANGUAGES CXX)
if(NOT EMSCRIPTEN)
    message(FATAL_ERROR "Use emcmake to configure the OpenMM2 city module")
endif()

set(OPENMM2_ROOT "" CACHE PATH "Pinned OpenMM2 checkout")
if(NOT EXISTS "${OPENMM2_ROOT}/src/vector/matrix34.cpp")
    message(FATAL_ERROR "Set OPENMM2_ROOT to the pinned source in midtown-madness-2/sources.json")
endif()
include("${CMAKE_CURRENT_SOURCE_DIR}/../../../scripts/stage_engine.cmake")
set(OPENMM2_MATH "${CMAKE_CURRENT_BINARY_DIR}/openmm2")
stage_engine(openmm2 "${OPENMM2_ROOT}" "${OPENMM2_MATH}")

set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
    "${CMAKE_CURRENT_SOURCE_DIR}/stage_types.py" "${OPENMM2_ROOT}/src/vehicle/caraudiocontainer.cpp")
execute_process(COMMAND "${MIDTOWN_PYTHON}" -B "${CMAKE_CURRENT_SOURCE_DIR}/stage_types.py"
    "${OPENMM2_ROOT}" "${OPENMM2_MATH}/types.inc" COMMAND_ERROR_IS_FATAL ANY)
add_executable(mm2_types audio_types.cpp)
target_compile_features(mm2_types PRIVATE cxx_std_17)
target_compile_options(mm2_types PRIVATE -Wall -Wextra -Wpedantic -Werror)
target_include_directories(mm2_types PRIVATE "${OPENMM2_MATH}")
target_link_options(mm2_types PRIVATE --no-entry
    "SHELL:-s ENVIRONMENT=web,node"
    "SHELL:-s EXPORTED_FUNCTIONS=['_mm2_register']"
    "SHELL:-s EXPORTED_RUNTIME_METHODS=['ccall']"
    "SHELL:-s EXPORT_ES6=1"
    "SHELL:-s EXPORT_NAME=createMM2Types"
    "SHELL:-s FILESYSTEM=0"
    "SHELL:-s MODULARIZE=1")
set_target_properties(mm2_types PROPERTIES OUTPUT_NAME "mm2-types" SUFFIX ".mjs"
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/dist")

add_executable(mm2_city city_camera.cpp
    "${OPENMM2_MATH}/matrix34.cpp" "${OPENMM2_MATH}/matrix44.cpp")
target_compile_features(mm2_city PRIVATE cxx_std_17)
target_include_directories(mm2_city PRIVATE "${OPENMM2_MATH}")
# Matrix44::Dot uses SSE shuffles and float vectors. Emscripten maps
# these instructions to the standard 128-bit WebAssembly SIMD extension.
target_compile_options(mm2_city PRIVATE -Wall -Wextra -Wpedantic -Werror -msimd128 -msse)
target_link_options(mm2_city PRIVATE --no-entry -msimd128
    "SHELL:-s ENVIRONMENT=web,node"
    "SHELL:-s ALLOW_MEMORY_GROWTH=1"
    "SHELL:-s ABORTING_MALLOC=0"
    "SHELL:-s EXPORTED_FUNCTIONS=['_mm2_project','_malloc','_free']"
    "SHELL:-s EXPORTED_RUNTIME_METHODS=['HEAPF32']"
    "SHELL:-s EXPORT_ES6=1"
    "SHELL:-s EXPORT_NAME=createMM2City"
    "SHELL:-s FILESYSTEM=0"
    "SHELL:-s MODULARIZE=1")
set_target_properties(mm2_city PROPERTIES
    OUTPUT_NAME "mm2-city" SUFFIX ".mjs"
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/dist")

# The frame library has no dependencies on the Windows loader or on a live
# SDL device. Only the types in the supplied SDL headers are needed.
set(FRAME_ROOT "${CMAKE_CURRENT_BINARY_DIR}/frame")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/stage_frame.py")
foreach(source input/eventq.h input/eventq.cpp input/mouse.h gfx/sdlpipe.cpp
        input/input.h input/input.cpp input/joystick.h data/timer.h data/timer.cpp
        node/camera.h node/camera.cpp node/cullmgr.h node/cullmgr.cpp
        data/base.h node/node.h node/node.cpp node/root.h node/root.cpp
        node/cullable.h node/cullable.cpp node/linear.h testgame.cpp)
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${OPENMM2_ROOT}/src/${source}")
endforeach()
execute_process(COMMAND "${MIDTOWN_PYTHON}" -B "${CMAKE_CURRENT_SOURCE_DIR}/stage_frame.py"
    "${OPENMM2_ROOT}" "${FRAME_ROOT}" COMMAND_ERROR_IS_FATAL ANY)
add_executable(mm2_frame frame.cpp "${OPENMM2_MATH}/matrix34.cpp"
    "${FRAME_ROOT}/input/eventq.cpp" "${FRAME_ROOT}/node/cullable.cpp"
    "${FRAME_ROOT}/input/input.cpp" "${FRAME_ROOT}/data/timer.cpp"
    "${FRAME_ROOT}/node/node.cpp" "${FRAME_ROOT}/node/root.cpp")
target_compile_features(mm2_frame PRIVATE cxx_std_17)
target_include_directories(mm2_frame PRIVATE "${FRAME_ROOT}" "${OPENMM2_MATH}")
target_include_directories(mm2_frame SYSTEM PRIVATE "${OPENMM2_ROOT}/vendor/sdl2/include")
target_compile_options(mm2_frame PRIVATE -Wall -Wextra -Wpedantic -Werror -msimd128 -msse)
target_link_options(mm2_frame PRIVATE --no-entry -msimd128
    "SHELL:-s ENVIRONMENT=web,node"
    "SHELL:-s EXPORTED_FUNCTIONS=['_mm2_clear_input','_mm2_begin','_mm2_step','_mm2_key','_mm2_pointer','_mm2_pop','_mm2_buffer','_mm2_pose','_mm2_world_point']"
    "SHELL:-s EXPORTED_RUNTIME_METHODS=['HEAP32','HEAPF32','ccall']"
    "SHELL:-s EXPORT_ES6=1"
    "SHELL:-s EXPORT_NAME=createMM2Frame"
    "SHELL:-s FILESYSTEM=0"
    "SHELL:-s MODULARIZE=1")
set_target_properties(mm2_frame PROPERTIES OUTPUT_NAME "mm2-frame" SUFFIX ".mjs"
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/dist")

# The engineering model is independently replaceable. No kinematic
# assumptions are compiled into the supplied OpenMM2 engine methods.
add_executable(mm2_motion motion.cpp)
target_compile_features(mm2_motion PRIVATE cxx_std_17)
target_compile_options(mm2_motion PRIVATE -Wall -Wextra -Wpedantic -Werror)
target_link_options(mm2_motion PRIVATE --no-entry
    "SHELL:-s ENVIRONMENT=web,node"
    "SHELL:-s EXPORTED_FUNCTIONS=['_tick']"
    "SHELL:-s EXPORTED_RUNTIME_METHODS=['HEAPF64']"
    "SHELL:-s EXPORT_ES6=1"
    "SHELL:-s EXPORT_NAME=createMM2Motion"
    "SHELL:-s FILESYSTEM=0"
    "SHELL:-s MODULARIZE=1")
set_target_properties(mm2_motion PROPERTIES OUTPUT_NAME "mm2-motion" SUFFIX ".mjs"
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/dist")

foreach(file archive.mjs city.mjs surfaces.mjs camera.mjs inspector.mjs frame.mjs driving.mjs
        motion.mjs controls.mjs medians.mjs bounds.mjs vehiclemesh.mjs races.mjs walls.mjs
        chase.mjs facades.mjs architecture.mjs landmarks.mjs streets.mjs sky.mjs radar.mjs bench.mjs instance.mjs trial.mjs course.mjs ghost.mjs
        profile.mjs hud.mjs reach.mjs roofs.mjs sound.mjs audio-ui.mjs catalog.mjs event-rules.mjs
        materials.mjs paint-ui.mjs texture.mjs pov.mjs placement.mjs legacy.mjs
        game-adapter.js framework.mjs wasm-game-config.js wasm-game-data.json wasm-game.json track.svg)
    configure_file("${file}" "${CMAKE_BINARY_DIR}/dist/${file}" COPYONLY)
endforeach()

# The framework owns the sole HTML page and the WebGL canvas. Reuse the
# offline inspection fixture's native controls inside a scoped shadow tree.
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
    "${CMAKE_CURRENT_SOURCE_DIR}/index.html" "${CMAKE_CURRENT_SOURCE_DIR}/hud.css")
file(READ "index.html" FIXTURE)
file(READ "hud.css" HUD_STYLE)
string(REGEX MATCH "<style>.*</style>" PANEL_STYLE "${FIXTURE}")
string(REGEX MATCH "<main>.*</main>" SCREEN "${FIXTURE}")
if(NOT PANEL_STYLE OR NOT SCREEN OR SCREEN MATCHES "<script")
    message(FATAL_ERROR "Expected an inert native instrument panel")
endif()
string(REGEX REPLACE "<canvas id=\"perspective\"[^>]*></canvas>" "" SCREEN "${SCREEN}")
configure_file("instruments.in" "${CMAKE_BINARY_DIR}/dist/instruments.html" @ONLY)

enable_testing()
find_program(NODE_EXECUTABLE node REQUIRED)
add_test(NAME mm2_city_camera
    COMMAND "${NODE_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/test_camera.mjs"
        "$<TARGET_FILE_DIR:mm2_city>/camera.mjs")
add_test(NAME mm2_frame_input
    COMMAND "${NODE_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/test_frame.mjs"
        "$<TARGET_FILE_DIR:mm2_frame>/frame.mjs")
add_test(NAME mm2_motion
    COMMAND "${NODE_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/test_motion.mjs"
        "$<TARGET_FILE_DIR:mm2_motion>/motion.mjs")
add_test(NAME mm2_grade
    COMMAND "${NODE_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/test_grade.mjs"
        "$<TARGET_FILE_DIR:mm2_motion>/motion.mjs")
add_test(NAME mm2_vehicle_ui
    COMMAND "${NODE_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/test_bench.mjs"
        "$<TARGET_FILE_DIR:mm2_motion>/bench.mjs")
add_test(NAME mm2_placement
    COMMAND "${NODE_EXECUTABLE}" --test "${CMAKE_CURRENT_SOURCE_DIR}/placement.test.mjs")
add_test(NAME mm2_legacy
    COMMAND "${CMAKE_COMMAND}" -E env "MM2_TEST_DIST=$<TARGET_FILE_DIR:mm2_motion>"
        "${NODE_EXECUTABLE}" --test "${CMAKE_CURRENT_SOURCE_DIR}/legacy.test.mjs")
add_test(NAME mm2_time_trial
    COMMAND "${NODE_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/test_trial.mjs"
        "$<TARGET_FILE_DIR:mm2_motion>/trial.mjs")
add_test(NAME mm2_framework
    COMMAND "${NODE_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/test_framework.mjs"
        "$<TARGET_FILE_DIR:mm2_motion>/framework.mjs")
add_test(NAME mm2_presets
    COMMAND "${NODE_EXECUTABLE}" --test "${CMAKE_CURRENT_SOURCE_DIR}/event-rules.test.mjs"
        "${CMAKE_CURRENT_SOURCE_DIR}/catalog.test.mjs")
add_test(NAME mm2_audio_types
    COMMAND "${NODE_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/test_types.mjs"
        "$<TARGET_FILE_DIR:mm2_types>/sound.mjs")
add_test(NAME mm2_city_formats
    COMMAND "${NODE_EXECUTABLE}" --test "${CMAKE_CURRENT_SOURCE_DIR}/archive.test.mjs"
        "${CMAKE_CURRENT_SOURCE_DIR}/controls.test.mjs" "${CMAKE_CURRENT_SOURCE_DIR}/medians.test.mjs"
        "${CMAKE_CURRENT_SOURCE_DIR}/bounds.test.mjs" "${CMAKE_CURRENT_SOURCE_DIR}/vehiclemesh.test.mjs"
        "${CMAKE_CURRENT_SOURCE_DIR}/races.test.mjs"
        "${CMAKE_CURRENT_SOURCE_DIR}/walls.test.mjs" "${CMAKE_CURRENT_SOURCE_DIR}/chase.test.mjs"
        "${CMAKE_CURRENT_SOURCE_DIR}/facades.test.mjs" "${CMAKE_CURRENT_SOURCE_DIR}/streets.test.mjs"
        "${CMAKE_CURRENT_SOURCE_DIR}/landmarks.test.mjs"
        "${CMAKE_CURRENT_SOURCE_DIR}/architecture.test.mjs" "${CMAKE_CURRENT_SOURCE_DIR}/sky.test.mjs"
        "${CMAKE_CURRENT_SOURCE_DIR}/radar.test.mjs"
        "${CMAKE_CURRENT_SOURCE_DIR}/instance.test.mjs"
        "${CMAKE_CURRENT_SOURCE_DIR}/course.test.mjs" "${CMAKE_CURRENT_SOURCE_DIR}/ghost.test.mjs"
        "${CMAKE_CURRENT_SOURCE_DIR}/materials.test.mjs" "${CMAKE_CURRENT_SOURCE_DIR}/texture.test.mjs"
        "${CMAKE_CURRENT_SOURCE_DIR}/hud.test.mjs"
        "${CMAKE_CURRENT_SOURCE_DIR}/profile.test.mjs"
        "${CMAKE_CURRENT_SOURCE_DIR}/sound.test.mjs" "${CMAKE_CURRENT_SOURCE_DIR}/reach.test.mjs"
        "${CMAKE_CURRENT_SOURCE_DIR}/roofs.test.mjs"
        "${CMAKE_CURRENT_SOURCE_DIR}/city.test.mjs" "${CMAKE_CURRENT_SOURCE_DIR}/surfaces.test.mjs"
        "${CMAKE_CURRENT_SOURCE_DIR}/driving.test.mjs")
