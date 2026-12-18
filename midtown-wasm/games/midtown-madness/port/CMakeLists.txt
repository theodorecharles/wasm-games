cmake_minimum_required(VERSION 3.20)

project(Open1560WasmProbe LANGUAGES C CXX)

if(NOT EMSCRIPTEN)
    message(FATAL_ERROR "Configure this directory with emcmake")
endif()

set(OPEN1560_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/.." CACHE PATH "Pinned Open1560 checkout")
set(OPEN1560_CODE "${CMAKE_CURRENT_BINARY_DIR}/open1560")
set(MM1_ARCHIVE "" CACHE FILEPATH "Optional owner-supplied AngelRes archive for CTest")
set(MM1_CORE "" CACHE FILEPATH "Optional owner-supplied CORE.AR for Chicago geometry tests")
if(NOT EXISTS "${OPEN1560_ROOT}/code/midtown/stream/ares_format.h")
    message(FATAL_ERROR "Set OPEN1560_ROOT to the checkout pinned in midtown-madness/sources.json")
endif()

include("${CMAKE_CURRENT_SOURCE_DIR}/../../../scripts/stage_engine.cmake")
stage_engine(open1560 "${OPEN1560_ROOT}" "${OPEN1560_CODE}")

# Link the original name normalization, expansion and binary search. The
# linker drops the unused Win32 stream and pager methods from this slice.
add_executable(mm1_asset_probe asset_probe.cpp ground_query.cpp
    "${OPEN1560_CODE}/stream/vfsystem.cpp"
    "${OPEN1560_CODE}/mmdyna/poly.cpp"
)
add_library(mm1_engine_options INTERFACE)
target_compile_features(mm1_engine_options INTERFACE cxx_std_17)
target_compile_definitions(mm1_engine_options INTERFACE
    ARTS_STANDALONE
    ARTS_TARGET_BUILD=1560
)
target_compile_options(mm1_engine_options INTERFACE
    "-include${OPEN1560_CODE}/arts_pch.h"
    -Wall
    -Wextra
    -Wpedantic
)
target_include_directories(mm1_engine_options INTERFACE
    "${CMAKE_CURRENT_SOURCE_DIR}"
    "${OPEN1560_CODE}"
    "${OPEN1560_ROOT}/vendor/hedley"
    "${OPEN1560_ROOT}/vendor/mem"
)
target_link_libraries(mm1_asset_probe PRIVATE mm1_engine_options)
target_compile_options(mm1_asset_probe PRIVATE -Werror)

# Real engine objects that still depend on other Windows or assembly
# routines. Keep these separate from the standalone linked browser code.
set(MM1_PORTABILITY_SOURCES
    "${OPEN1560_CODE}/data7/callback.cpp"
    "${OPEN1560_CODE}/vector7/geomath.cpp"
    "${OPEN1560_CODE}/vector7/vector3.cpp"
)
foreach(subsystem mmgame mmcity mmai mmcar mmphysics mmdyna mmcamcs agiworld)
    file(GLOB sources "${OPEN1560_ROOT}/code/midtown/${subsystem}/*.cpp")
    foreach(source IN LISTS sources)
        get_filename_component(filename "${source}" NAME)
        list(APPEND MM1_PORTABILITY_SOURCES "${OPEN1560_CODE}/${subsystem}/${filename}")
    endforeach()
endforeach()
list(REMOVE_ITEM MM1_PORTABILITY_SOURCES "${OPEN1560_CODE}/mmdyna/poly.cpp")
add_library(mm1_portability OBJECT EXCLUDE_FROM_ALL ${MM1_PORTABILITY_SOURCES})
target_link_libraries(mm1_portability PRIVATE mm1_engine_options)
# Use the existing SSE2 rendering implementation instead of the MMX path.
target_compile_options(mm1_portability PRIVATE -msimd128 -msse2 -includeemmintrin.h)
target_compile_definitions(mm1_portability PRIVATE ARTS_ENABLE_KNI)

set(MM1_SDL_SYSROOT "" CACHE PATH "Optional Emscripten sysroot containing the matching SDL3 library and headers")
set(MM1_JPEG_SYSROOT "" CACHE PATH "Optional Emscripten sysroot containing IJG libjpeg and its own headers")
add_library(mm1_png STATIC EXCLUDE_FROM_ALL "${OPEN1560_ROOT}/vendor/miniz/miniz.c")
target_compile_definitions(mm1_png PUBLIC MINIZ_NO_ARCHIVE_APIS MINIZ_NO_STDIO)
target_include_directories(mm1_png PUBLIC "${OPEN1560_ROOT}/vendor/miniz")
set(MM1_STARTUP_SOURCES)
foreach(subsystem arts7 eventq7 mmcityinfo data7 stream vector7 core memory agi agisdl agisw agirend)
    file(GLOB sources "${OPEN1560_ROOT}/code/midtown/${subsystem}/*.cpp")
    foreach(source IN LISTS sources)
        get_filename_component(filename "${source}" NAME)
        list(APPEND MM1_STARTUP_SOURCES "${OPEN1560_CODE}/${subsystem}/${filename}")
    endforeach()
endforeach()
# Keep separate object targets disjoint. The Win32 message dispatch
# interface is unused by the SDL3 event handler. The browser host
# supplies address diagnostics in place of the Win32 stack resolver.
foreach(skip data7/callback stream/vfsystem eventq7/dispatchable vector7/geomath
             vector7/vector3 memory/stack)
    list(REMOVE_ITEM MM1_STARTUP_SOURCES "${OPEN1560_CODE}/${skip}.cpp")
endforeach()
include("${OPEN1560_CODE}/units.cmake")
list(APPEND MM1_STARTUP_SOURCES ${MM1_UNIT_SOURCES})
list(REMOVE_ITEM MM1_STARTUP_SOURCES ${MM1_PORTABILITY_SOURCES})
list(REMOVE_DUPLICATES MM1_STARTUP_SOURCES)
set(MM1_AUDIO_SOURCES web_audio.cpp web_sound_buffer.cpp web_spatial.cpp web_wave.cpp)
function(mm1_browser_audio target)
    foreach(script IN ITEMS web_audio.js web_spatial.js)
        set(source "${CMAKE_CURRENT_SOURCE_DIR}/${script}")
        target_link_options(${target} PRIVATE "SHELL:--pre-js \"${source}\"")
        set_property(TARGET ${target} APPEND PROPERTY LINK_DEPENDS "${source}")
    endforeach()
endfunction()
add_library(mm1_startup OBJECT EXCLUDE_FROM_ALL
    browser_host.cpp
    ${MM1_AUDIO_SOURCES}
    "${OPEN1560_CODE}/native_math.cpp"
    "${OPEN1560_CODE}/native_globals.cpp"
    "${OPEN1560_CODE}/launch_options.cpp"
    "${OPEN1560_CODE}/pcwindis/dxinit.cpp"
    "${OPEN1560_CODE}/pcwindis/dxsetup.cpp"
    "${OPEN1560_CODE}/localize/localize.cpp"
    "${OPEN1560_CODE}/pcwindis/setupdata.cpp"
    "${OPEN1560_CODE}/mmui/graphics.cpp"
    "${OPEN1560_CODE}/mmwidget/menu.cpp"
    "${OPEN1560_CODE}/midtown.cpp"
    "${OPEN1560_CODE}/toolmgr/toolmgr.cpp"
    ${MM1_STARTUP_SOURCES}
)
target_link_libraries(mm1_startup PRIVATE mm1_engine_options)
set_source_files_properties("${OPEN1560_CODE}/agi/screenshot.cpp" PROPERTIES
    INCLUDE_DIRECTORIES "${OPEN1560_ROOT}/vendor/miniz"
    COMPILE_DEFINITIONS "MINIZ_NO_ARCHIVE_APIS;MINIZ_NO_STDIO")
target_compile_options(mm1_startup PRIVATE -msimd128 -msse2 -includeemmintrin.h)
target_compile_definitions(mm1_startup PRIVATE ARTS_ENABLE_KNI ARTS_NO_EXCEPTION_CATCHING)
set(MM1_FREETYPE_SYSROOT "" CACHE PATH "Optional cached FreeType and zlib WASM sysroot")
set(MM1_FT_HEADERS "${OPEN1560_ROOT}/vendor/freetype-2.10.4/include")
if(MM1_FREETYPE_SYSROOT)
    set(MM1_FT_HEADERS "${MM1_FREETYPE_SYSROOT}/include/freetype2")
    set(MM1_FT_LIBRARY "${MM1_FREETYPE_SYSROOT}/lib/wasm32-emscripten/libfreetype.a")
    set(MM1_FT_ZLIB "${MM1_FREETYPE_SYSROOT}/lib/wasm32-emscripten/libz.a")
    if(NOT EXISTS "${MM1_FT_HEADERS}/ft2build.h" OR NOT EXISTS "${MM1_FT_LIBRARY}"
       OR NOT EXISTS "${MM1_FT_ZLIB}")
        message(FATAL_ERROR "MM1_FREETYPE_SYSROOT needs FreeType headers, libfreetype.a and libz.a")
    endif()
endif()
set_source_files_properties("${OPEN1560_CODE}/mmeffects/mmtext_freetype.cpp"
    PROPERTIES INCLUDE_DIRECTORIES "${MM1_FT_HEADERS}")
set_source_files_properties("${OPEN1560_CODE}/units/reverb.cpp"
    PROPERTIES INCLUDE_DIRECTORIES "${OPEN1560_ROOT}/vendor")
if(MM1_JPEG_SYSROOT)
    set(MM1_JPEG_LIB "${MM1_JPEG_SYSROOT}/lib/wasm32-emscripten/libjpeg.a")
    if(NOT EXISTS "${MM1_JPEG_LIB}" OR NOT EXISTS "${MM1_JPEG_SYSROOT}/include/jpeglib.h")
        message(FATAL_ERROR "MM1_JPEG_SYSROOT needs a matching jpeglib.h and libjpeg.a")
    endif()
    # Use the exact header supplied with the library. Its decompressor
    # object and source type differ from those of the game's mmdjpeg.
    set_source_files_properties("${OPEN1560_CODE}/units/textures.cpp" PROPERTIES
        COMPILE_DEFINITIONS MM1_HAVE_JPEG
        COMPILE_OPTIONS "-idirafter${MM1_JPEG_SYSROOT}/include")
endif()
if(MM1_SDL_SYSROOT)
    set(MM1_SDL_LIB "${MM1_SDL_SYSROOT}/lib/wasm32-emscripten/libSDL3.a")
    if(NOT EXISTS "${MM1_SDL_LIB}" OR NOT EXISTS "${MM1_SDL_SYSROOT}/include/SDL3/SDL_version.h")
        message(FATAL_ERROR "MM1_SDL_SYSROOT needs SDL3 headers and the corresponding libSDL3.a")
    endif()
    # Keep libc++ and the toolchain's system headers first.
    target_compile_options(mm1_engine_options INTERFACE "-idirafter${MM1_SDL_SYSROOT}/include")
    # The full application uses the original entry and SDL3 software renderer.
    add_executable(mm1_engine_link EXCLUDE_FROM_ALL
        browser_services.cpp
        "${OPEN1560_CODE}/stream/vfsystem.cpp"
        "${OPEN1560_CODE}/mmdyna/poly.cpp"
        $<TARGET_OBJECTS:mm1_startup> $<TARGET_OBJECTS:mm1_portability>)
    target_link_libraries(mm1_engine_link PRIVATE mm1_engine_options mm1_png "${MM1_SDL_LIB}")
    mm1_browser_audio(mm1_engine_link)
    if(MM1_JPEG_SYSROOT)
        target_link_libraries(mm1_engine_link PRIVATE "${MM1_JPEG_LIB}")
    endif()
    if(MM1_FREETYPE_SYSROOT)
        target_link_libraries(mm1_engine_link PRIVATE "${MM1_FT_LIBRARY}" "${MM1_FT_ZLIB}")
    endif()
    target_compile_options(mm1_engine_link PRIVATE -msimd128 -msse2 -includeemmintrin.h)
    target_compile_definitions(mm1_engine_link PRIVATE ARTS_ENABLE_KNI ARTS_NO_EXCEPTION_CATCHING)
    target_link_options(mm1_engine_link PRIVATE -msimd128 -msse2 -Wl,--error-limit=0
        "SHELL:-s ENVIRONMENT=web" "SHELL:-s ASYNCIFY=1" "SHELL:-s ALLOW_MEMORY_GROWTH=1"
        "SHELL:-s ERROR_ON_UNDEFINED_SYMBOLS=1" "SHELL:-s MODULARIZE=1" "SHELL:-s EXPORT_ES6=1"
        "SHELL:-s STACK_SIZE=2097152" "SHELL:-s ASYNCIFY_STACK_SIZE=524288"
        "SHELL:-s INITIAL_MEMORY=201326592" "SHELL:-s EXIT_RUNTIME=1"
        "SHELL:-s EXPORTED_RUNTIME_METHODS=FS,IDBFS,callMain" -lidbfs.js)
    set_target_properties(mm1_engine_link PROPERTIES SUFFIX ".mjs")
else()
    target_include_directories(mm1_engine_options INTERFACE "${OPEN1560_ROOT}/vendor/SDL3/include")
endif()

target_link_options(mm1_asset_probe PRIVATE
    --no-entry
    "SHELL:-s ALLOW_MEMORY_GROWTH=1"
    "SHELL:-s ABORTING_MALLOC=0"
    "SHELL:-s ENVIRONMENT=web,node"
    "SHELL:-s EXPORTED_FUNCTIONS=['_mm1_probe_archive','_mm1_index_archive','_mm1_ground_height','_malloc','_free']"
    "SHELL:-s EXPORTED_RUNTIME_METHODS=['HEAPU8','UTF8ToString']"
    "SHELL:-s EXPORT_ES6=1"
    "SHELL:-s EXPORT_NAME=createMM1AssetProbe"
    "SHELL:-s FILESYSTEM=0"
    "SHELL:-s MODULARIZE=1"
)
set_target_properties(mm1_asset_probe PROPERTIES
    OUTPUT_NAME "mm1-asset-probe"
    SUFFIX ".mjs"
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/dist"
)

configure_file(index.html "${CMAKE_BINARY_DIR}/dist/index.html" COPYONLY)
configure_file(probe-ui.mjs "${CMAKE_BINARY_DIR}/dist/probe-ui.mjs" COPYONLY)
configure_file(archive.mjs "${CMAKE_BINARY_DIR}/dist/archive.mjs" COPYONLY)
configure_file(geometry.mjs "${CMAKE_BINARY_DIR}/dist/geometry.mjs" COPYONLY)
configure_file(texture.mjs "${CMAKE_BINARY_DIR}/dist/texture.mjs" COPYONLY)
configure_file(scene.mjs "${CMAKE_BINARY_DIR}/dist/scene.mjs" COPYONLY)
configure_file(facades.mjs "${CMAKE_BINARY_DIR}/dist/facades.mjs" COPYONLY)
configure_file(render.mjs "${CMAKE_BINARY_DIR}/dist/render.mjs" COPYONLY)
configure_file(scene-ui.mjs "${CMAKE_BINARY_DIR}/dist/scene-ui.mjs" COPYONLY)
configure_file(ground.mjs "${CMAKE_BINARY_DIR}/dist/ground.mjs" COPYONLY)

enable_testing()
find_program(NODE_EXECUTABLE node REQUIRED)
add_executable(mm1_web_wave_test test_web_wave.cpp web_wave.cpp)
target_compile_features(mm1_web_wave_test PRIVATE cxx_std_17)
target_link_options(mm1_web_wave_test PRIVATE "SHELL:-s ENVIRONMENT=node")
add_test(NAME mm1_web_wave_contract COMMAND "${NODE_EXECUTABLE}" "$<TARGET_FILE:mm1_web_wave_test>")
function(mm1_audio_test name script)
    set(target "mm1_web_${name}_test")
    add_executable(${target} test_web_${name}.cpp ${MM1_AUDIO_SOURCES})
    target_compile_features(${target} PRIVATE cxx_std_17)
    mm1_browser_audio(${target})
    target_link_options(${target} PRIVATE --no-entry "SHELL:-s ENVIRONMENT=node"
        "SHELL:-s MODULARIZE=1" "SHELL:-s EXPORT_ES6=1")
    set_target_properties(${target} PROPERTIES SUFFIX ".mjs")
    add_test(NAME mm1_web_${name}_contract COMMAND "${NODE_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/${script}" "$<TARGET_FILE:${target}>")
endfunction()
mm1_audio_test(audio test_audio_wasm.mjs)
mm1_audio_test(interop test_audio_interop.mjs)
add_test(NAME mm1_web_audio_graph COMMAND "${NODE_EXECUTABLE}" --test
    "${CMAKE_CURRENT_SOURCE_DIR}/test_web_audio.mjs"
    "${CMAKE_CURRENT_SOURCE_DIR}/test_web_spatial.mjs")
if(MM1_JPEG_SYSROOT)
    add_executable(mm1_jpeg_test jpeg_test.cpp)
    target_compile_definitions(mm1_jpeg_test PRIVATE MM1_HAVE_JPEG)
    target_compile_options(mm1_jpeg_test PRIVATE "-idirafter${MM1_JPEG_SYSROOT}/include")
    target_link_libraries(mm1_jpeg_test PRIVATE mm1_engine_options "${MM1_JPEG_LIB}")
    target_link_options(mm1_jpeg_test PRIVATE "SHELL:-s ENVIRONMENT=node")
    add_test(NAME mm1_jpeg_contract COMMAND "${NODE_EXECUTABLE}" "$<TARGET_FILE:mm1_jpeg_test>")
endif()
add_executable(mm1_clock_test clock_test.cpp browser_host.cpp
    "${OPEN1560_CODE}/data7/timer.cpp"
    "${OPEN1560_CODE}/data7/utimer.cpp"
)
target_link_libraries(mm1_clock_test PRIVATE mm1_engine_options)
target_compile_options(mm1_clock_test PRIVATE -Werror)
target_link_options(mm1_clock_test PRIVATE "SHELL:-s ENVIRONMENT=node" "SHELL:-s ASYNCIFY=1"
    "SHELL:-s EXIT_RUNTIME=1")
if(MM1_SDL_SYSROOT)
    target_compile_definitions(mm1_clock_test PRIVATE MM1_VERIFY_SDL)
    target_link_libraries(mm1_clock_test PRIVATE "${MM1_SDL_LIB}")
    add_executable(mm1_stream_test stream_test.cpp
        "${OPEN1560_CODE}/pcwindis/setupdata.cpp"
        "${OPEN1560_CODE}/agi/surface.cpp"
        "${OPEN1560_CODE}/stream/filestream.cpp"
        "${OPEN1560_CODE}/stream/fsystem.cpp"
        "${OPEN1560_CODE}/stream/hfsystem.cpp"
        "${OPEN1560_CODE}/stream/vfsystem.cpp"
        "${OPEN1560_CODE}/stream/vstream.cpp"
        "${OPEN1560_CODE}/stream/stream.cpp"
        "${OPEN1560_CODE}/data7/base.cpp"
        "${OPEN1560_CODE}/data7/metaclass.cpp"
        "${OPEN1560_CODE}/data7/mutex.cpp"
        "${OPEN1560_CODE}/data7/ipc.cpp"
        "${OPEN1560_CODE}/data7/printer.cpp"
        "${OPEN1560_CODE}/data7/quitf.cpp"
        "${OPEN1560_CODE}/data7/callback.cpp"
        "${OPEN1560_CODE}/core/assert.cpp")
    target_link_libraries(mm1_stream_test PRIVATE mm1_engine_options "${MM1_SDL_LIB}")
    target_compile_options(mm1_stream_test PRIVATE -msimd128 -msse2 -includeemmintrin.h)
    target_compile_definitions(mm1_stream_test PRIVATE ARTS_ENABLE_KNI)
    target_link_options(mm1_stream_test PRIVATE "SHELL:-s ENVIRONMENT=node" "SHELL:-s ASYNCIFY=1")
    add_test(NAME mm1_stream_contract COMMAND "${NODE_EXECUTABLE}" "$<TARGET_FILE:mm1_stream_test>")
endif()
add_test(NAME mm1_cooperative_clock COMMAND "${NODE_EXECUTABLE}" "$<TARGET_FILE:mm1_clock_test>")
set_tests_properties(mm1_cooperative_clock PROPERTIES TIMEOUT 10 PASS_REGULAR_EXPRESSION "Frame clock passed")
add_executable(mm1_input_test input_test.cpp "${OPEN1560_CODE}/eventq7/keys.cpp")
target_link_libraries(mm1_input_test PRIVATE mm1_engine_options)
target_compile_options(mm1_input_test PRIVATE -Werror)
target_link_options(mm1_input_test PRIVATE "SHELL:-s ENVIRONMENT=node")
add_test(NAME mm1_input_contract COMMAND "${NODE_EXECUTABLE}" "$<TARGET_FILE:mm1_input_test>")
add_executable(mm1_files_test files_test.cpp)
target_link_libraries(mm1_files_test PRIVATE mm1_engine_options)
target_compile_options(mm1_files_test PRIVATE -Werror)
target_link_options(mm1_files_test PRIVATE "SHELL:-s ENVIRONMENT=node")
add_test(NAME mm1_files_contract COMMAND "${NODE_EXECUTABLE}" "$<TARGET_FILE:mm1_files_test>")
set(MM1_HEAP_SOURCES browser_host.cpp
    "${OPEN1560_CODE}/memory/allocator.cpp"
    "${OPEN1560_CODE}/memory/valloc.cpp"
    "${OPEN1560_CODE}/memory/stub.cpp"
    "${OPEN1560_CODE}/core/assert.cpp"
    "${OPEN1560_CODE}/core/string.cpp"
    "${OPEN1560_CODE}/data7/printer.cpp"
    "${OPEN1560_CODE}/data7/quitf.cpp"
    "${OPEN1560_CODE}/data7/ticketlock.cpp")
if(MM1_SDL_SYSROOT)
    target_sources(mm1_stream_test PRIVATE ${MM1_HEAP_SOURCES}
        "${OPEN1560_CODE}/mmcityinfo/cityinfo.cpp"
        "${OPEN1560_CODE}/units/rotate.cpp"
        "${OPEN1560_CODE}/units/constants.cpp"
        "${OPEN1560_CODE}/units/positions.cpp"
        "${OPEN1560_CODE}/units/metadata.cpp")
endif()
add_executable(mm1_heap_test heap_test.cpp ${MM1_HEAP_SOURCES})
target_link_libraries(mm1_heap_test PRIVATE mm1_engine_options)
target_compile_options(mm1_heap_test PRIVATE -msimd128 -msse2 -includeemmintrin.h)
target_link_options(mm1_heap_test PRIVATE "SHELL:-s ENVIRONMENT=node" "SHELL:-s ALLOW_MEMORY_GROWTH=1"
    "SHELL:-s ASYNCIFY=1" "SHELL:-s STACK_SIZE=262144")
add_test(NAME mm1_heap_contract COMMAND "${NODE_EXECUTABLE}" "$<TARGET_FILE:mm1_heap_test>")
set_tests_properties(mm1_heap_contract PROPERTIES TIMEOUT 10)
if(MM1_SDL_SYSROOT)
    add_executable(mm1_capture_test capture_test.cpp ${MM1_HEAP_SOURCES}
        "${OPEN1560_CODE}/agi/pipeline.cpp"
        "${OPEN1560_CODE}/agi/surface.cpp"
        "${OPEN1560_CODE}/agi/screenshot.cpp"
        "${OPEN1560_CODE}/data7/callback.cpp"
        "${OPEN1560_CODE}/data7/ipc.cpp"
        "${OPEN1560_CODE}/data7/mutex.cpp")
    target_link_libraries(mm1_capture_test PRIVATE mm1_engine_options mm1_png "${MM1_SDL_LIB}")
    target_compile_options(mm1_capture_test PRIVATE -msimd128 -msse2 -includeemmintrin.h)
    target_compile_definitions(mm1_capture_test PRIVATE ARTS_ENABLE_KNI ARTS_NO_EXCEPTION_CATCHING)
    target_link_options(mm1_capture_test PRIVATE "SHELL:-s ENVIRONMENT=node"
        "SHELL:-s ASYNCIFY=1" "SHELL:-s STACK_SIZE=262144")
    add_test(NAME mm1_capture_contract COMMAND "${NODE_EXECUTABLE}" "$<TARGET_FILE:mm1_capture_test>")
endif()
add_executable(mm1_native_test native_test.cpp ${MM1_HEAP_SOURCES}
    "${OPEN1560_CODE}/units/simulation.cpp"
    "${OPEN1560_CODE}/units/rotate.cpp"
    "${OPEN1560_CODE}/units/solver.cpp"
    "${OPEN1560_CODE}/units/statics.cpp"
    "${OPEN1560_CODE}/units/colors.cpp"
    "${OPEN1560_CODE}/agi/cmodel8.cpp"
    "${OPEN1560_CODE}/agi/cmodelx.cpp"
    "${OPEN1560_CODE}/mmnetwork/network.cpp"
    "${OPEN1560_CODE}/data7/callback.cpp"
    "${OPEN1560_CODE}/native_math.cpp" "${OPEN1560_CODE}/native_globals.cpp"
    "${OPEN1560_CODE}/launch_options.cpp"
    "${OPEN1560_CODE}/data7/args.cpp"
    "${OPEN1560_CODE}/mmcityinfo/state.cpp"
    "${OPEN1560_CODE}/vector7/matrix44.cpp")
target_link_libraries(mm1_native_test PRIVATE mm1_engine_options)
target_compile_options(mm1_native_test PRIVATE -msimd128 -msse2 -includeemmintrin.h)
target_compile_definitions(mm1_native_test PRIVATE ARTS_ENABLE_KNI ARTS_NO_EXCEPTION_CATCHING)
target_link_options(mm1_native_test PRIVATE "SHELL:-s ENVIRONMENT=node"
    "SHELL:-s ASYNCIFY=1" "SHELL:-s STACK_SIZE=262144")
add_test(NAME mm1_native_contract COMMAND "${NODE_EXECUTABLE}" "$<TARGET_FILE:mm1_native_test>")
add_executable(mm1_platform_test platform_test.cpp "${OPEN1560_CODE}/data7/callback.cpp")
target_link_libraries(mm1_platform_test PRIVATE mm1_engine_options)
target_compile_options(mm1_platform_test PRIVATE -Werror)
target_link_options(mm1_platform_test PRIVATE "SHELL:-s ENVIRONMENT=node")
add_test(NAME mm1_platform_contract
    COMMAND "${NODE_EXECUTABLE}" "$<TARGET_FILE:mm1_platform_test>"
)
add_test(NAME mm1_geometry_contract
    COMMAND "${NODE_EXECUTABLE}" --test "${CMAKE_CURRENT_SOURCE_DIR}/geometry.test.mjs"
)
add_test(NAME mm1_render_contract
    COMMAND "${NODE_EXECUTABLE}" --test "${CMAKE_CURRENT_SOURCE_DIR}/render.test.mjs"
)
add_test(NAME mm1_asset_probe_contract
    COMMAND "${NODE_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/test_probe.mjs"
        "$<TARGET_FILE:mm1_asset_probe>"
)
add_test(NAME mm1_asset_probe_ui
    COMMAND "${NODE_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/test_ui.mjs"
        "$<TARGET_FILE_DIR:mm1_asset_probe>/probe-ui.mjs"
        "${MM1_CORE}"
        "${MM1_ARCHIVE}"
)
if(MM1_ARCHIVE)
    add_test(NAME open1560_archive_probe
        COMMAND "${NODE_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/test_probe.mjs"
            "$<TARGET_FILE:mm1_asset_probe>"
            "${MM1_ARCHIVE}"
    )
endif()
if(MM1_CORE)
    add_test(NAME open1560_chicago_geometry
        COMMAND "${NODE_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/test_city.mjs"
            "$<TARGET_FILE:mm1_asset_probe>"
            "${MM1_CORE}"
            "${MM1_ARCHIVE}"
    )
endif()
