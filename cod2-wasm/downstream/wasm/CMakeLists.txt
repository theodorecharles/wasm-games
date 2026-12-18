cmake_minimum_required(VERSION 3.20)
project(cod2_downstream_wasm LANGUAGES C CXX)

if(NOT EMSCRIPTEN)
  message(FATAL_ERROR "Configure this target through scripts/build-web.sh")
endif()

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS ON)
set(COD2_SOURCE_ROOT "${CMAKE_CURRENT_LIST_DIR}/../.." CACHE PATH "Pinned OpenCoD2 source checkout")
set(COD2_ROOT "${COD2_SOURCE_ROOT}")
set(COD2_SRC "${COD2_ROOT}/src")

file(GLOB_RECURSE COD2_PC_C CONFIGURE_DEPENDS "${COD2_SRC}/PC/*.c")
file(GLOB_RECURSE COD2_MAC_C CONFIGURE_DEPENDS "${COD2_SRC}/Mac/*.c")
file(GLOB_RECURSE COD2_STUB_C CONFIGURE_DEPENDS "${COD2_SRC}/stubs/*.c")
file(GLOB COD2_ROOT_C CONFIGURE_DEPENDS "${COD2_SRC}/*.c")
set(COD2_CLIENT_SOURCES ${COD2_PC_C} ${COD2_MAC_C} ${COD2_STUB_C} ${COD2_ROOT_C})

# Use Emscripten's maintained zlib port, reconstructed portable data C, and a
# downstream browser entrypoint. No native x86/Mach-O assembly enters the build.
list(FILTER COD2_CLIENT_SOURCES EXCLUDE REGEX "/PC/zlib/(inflate|infblock|infcodes|inffast|inftrees|infutil|adler32|zutil)\\.c$")
list(FILTER COD2_CLIENT_SOURCES EXCLUDE REGEX "/(data|import_pointers|literals)\\.c$")
list(FILTER COD2_CLIENT_SOURCES EXCLUDE REGEX "/stubs/cpp_trampoline\\.c$")

list(FILTER COD2_CLIENT_SOURCES EXCLUDE REGEX "/stubs/zlib_alloc\\.c$")
# Carbon events, Finder paths, Resource Manager and window construction
# are unreachable in the SDL browser client.
list(FILTER COD2_CLIENT_SOURCES EXCLUDE REGEX "/Mac/Tools/Mac(AppleEvents|Builder|Folders|Resources|Strings|Tools)\\.c$")
# The reconstructed import of jpeg_memory_src is a data slot. Route the
# actual decoder call to a source manager built against the bundled JPEG 6b.
set_source_files_properties("${COD2_SRC}/PC/gfx_d3d/r_jpeg.c" PROPERTIES
  COMPILE_DEFINITIONS "jpeg_memory_src=cod2_jpeg_memory_src")

list(APPEND COD2_CLIENT_SOURCES
  "${COD2_SRC}/unix/linux_input.c"
  "${COD2_SRC}/unix/linux_net.c"
  "${COD2_SRC}/blobs/bss.c"
  "${COD2_ROOT}/build/native_gen/data32.c"
  "${COD2_ROOT}/build/native_gen/literals32.c"
  "${CMAKE_CURRENT_LIST_DIR}/web_jpeg.c"
  "${CMAKE_CURRENT_LIST_DIR}/web_main.c"
  "${CMAKE_CURRENT_LIST_DIR}/web_platform.c"
  "${CMAKE_CURRENT_LIST_DIR}/web_audio.c"
  "${CMAKE_CURRENT_LIST_DIR}/web_gl_compat.c")

add_library(cod2_client_objects OBJECT ${COD2_CLIENT_SOURCES})
target_compile_definitions(cod2_client_objects PRIVATE
  COD2_DOWNSTREAM_WASM=1
  COD2_FEATURE_WWW_DOWNLOAD=0
  COD2_FEATURE_PUNKBUSTER=0
  COD2_FEATURE_SCRIPT_DEBUGGER=0
  COD2_FEATURE_GAMEPAD=0
  COD2_FEATURE_SPLITSCREEN=0
  SDL_DISABLE_IMMINTRIN_H=1)
target_include_directories(cod2_client_objects PRIVATE
  "${CMAKE_CURRENT_LIST_DIR}/../.."
  "${COD2_ROOT}"
  "${COD2_SRC}"
  "${COD2_SRC}/headers"
  "${COD2_SRC}/PC/speex"
  "${CMAKE_CURRENT_LIST_DIR}")
target_compile_options(cod2_client_objects PRIVATE
  "SHELL:-s USE_SDL=2"
  -fno-common -fno-strict-aliasing -fwrapv -fno-strict-overflow
  -Wno-implicit-function-declaration -Wno-incompatible-pointer-types
  -Wno-int-conversion -Wno-return-type -Wno-deprecated-non-prototype
  -Wno-duplicate-decl-specifier -Wno-ignored-attributes)

# The native import table uses machine addresses for both globals and code.
# In Wasm each address is a data offset or a function-table entry.
find_package(Python3 REQUIRED COMPONENTS Interpreter)
find_program(COD2_NM NAMES emnm llvm-nm REQUIRED NO_CMAKE_FIND_ROOT_PATH)
set(import_generator "${CMAKE_CURRENT_LIST_DIR}/../../scripts/wasm-imports.py")
set(native_imports "${COD2_ROOT}/build/native_gen/import_pointers_native.c")
set(object_list "${CMAKE_CURRENT_BINARY_DIR}/import-objects-$<CONFIG>.txt")
set(wasm_imports "${CMAKE_CURRENT_BINARY_DIR}/import-pointers-$<CONFIG>.c")
file(GENERATE OUTPUT "${object_list}" CONTENT "$<JOIN:$<TARGET_OBJECTS:cod2_client_objects>,\n>\n")
add_custom_command(OUTPUT "${wasm_imports}"
  COMMAND "${Python3_EXECUTABLE}" "${import_generator}" "${COD2_NM}"
          "${object_list}" "${native_imports}" "${wasm_imports}"
  DEPENDS cod2_client_objects $<TARGET_OBJECTS:cod2_client_objects> "${import_generator}" "${native_imports}"
  VERBATIM)
add_library(cod2_wasm_imports OBJECT "${wasm_imports}")
target_include_directories(cod2_wasm_imports PRIVATE "${COD2_SRC}" "${COD2_SRC}/headers")

# The diagnostic package and the development client are separate artifacts.
# Desktop state, ARB programs and client arrays must share the same GL4ES
# translator. Emscripten's legacy GL emulation cannot run ARB programs.
set(COD2_GL4ES_LIBRARY "" CACHE FILEPATH "Pinned WebAssembly GL4ES static archive")
set(client_objects $<TARGET_OBJECTS:cod2_client_objects> $<TARGET_OBJECTS:cod2_wasm_imports>)
add_executable(cod2_client EXCLUDE_FROM_ALL ${client_objects})
add_executable(cod2_client_probe EXCLUDE_FROM_ALL client_probe.c ${client_objects})
target_include_directories(cod2_client_probe PRIVATE "${COD2_SRC}" "${COD2_SRC}/headers")
if(COD2_GL4ES_LIBRARY)
  target_link_libraries(cod2_client PRIVATE "${COD2_GL4ES_LIBRARY}")
  target_link_libraries(cod2_client_probe PRIVATE "${COD2_GL4ES_LIBRARY}")
endif()
set(client_link_options
  "-Wl,--fatal-warnings"
  "SHELL:-s USE_SDL=2"
  "SHELL:-s USE_ZLIB=1"
  "SHELL:-s USE_WEBGL2=1"
  "SHELL:-s MIN_WEBGL_VERSION=2"
  "SHELL:-s MAX_WEBGL_VERSION=2"
  "SHELL:-s FULL_ES2=1"
  # The largest unsigned-short world index can span 65536 interleaved
  # vertices at 64 bytes each. ES2 allocates its ring buffers on demand.
  "SHELL:-s GL_MAX_TEMP_BUFFER_SIZE=4194304"
  "SHELL:-s ALLOW_MEMORY_GROWTH=1"
  "SHELL:-s INITIAL_MEMORY=536870912"
  "SHELL:-s MAXIMUM_MEMORY=4294967296"
  "SHELL:-s EXIT_RUNTIME=0"
  "SHELL:-s ASSERTIONS=1"
  "SHELL:-s STACK_SIZE=8388608")
# The 28 retail archives total 3.69 GB. A worker can mount owner File
# objects with framework.mountOwnerFiles under /main before calling main.
target_link_options(cod2_client PRIVATE ${client_link_options}
  -g2
  "-sENVIRONMENT=web,worker" "-sMODULARIZE=1" "-sEXPORT_NAME=createCod2Client"
  "-sEXPORTED_RUNTIME_METHODS=FS,callMain" -lworkerfs.js -lidbfs.js
  "SHELL:--pre-js ${CMAKE_CURRENT_LIST_DIR}/web-platform.js")
option(COD2_WASM_CHECK_HEAP "Trace invalid accesses in private browser diagnostics" OFF)
if(COD2_WASM_CHECK_HEAP)
  # Wasm permits unaligned accesses in ZIP and image metadata.
  target_link_options(cod2_client PRIVATE "-sSAFE_HEAP=2")
endif()
set_property(TARGET cod2_client APPEND PROPERTY LINK_DEPENDS
  "${CMAKE_CURRENT_LIST_DIR}/web-platform.js")
target_link_options(cod2_client_probe PRIVATE ${client_link_options}
  -O0 -g2 "-sENVIRONMENT=node" "-sMODULARIZE=1" "-sEXPORTED_RUNTIME_METHODS=FS,NODEFS" -lnodefs.js)
set_target_properties(cod2_client_probe PROPERTIES
  SUFFIX ".js" LINKER_LANGUAGE CXX RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/client")
set_target_properties(cod2_client PROPERTIES
  OUTPUT_NAME "cod2"
  SUFFIX ".js"
  LINKER_LANGUAGE CXX
  RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/client")

add_executable(cod2_core_probe
  "${CMAKE_CURRENT_LIST_DIR}/core_probe.c"
  "${COD2_SRC}/PC/qcommon/md4.c")
target_compile_definitions(cod2_core_probe PRIVATE COD2_DOWNSTREAM_WASM_CORE_PROBE=1)
target_include_directories(cod2_core_probe PRIVATE "${CMAKE_CURRENT_LIST_DIR}")
target_compile_options(cod2_core_probe PRIVATE
  -Wall -Wextra -Wpedantic -ffunction-sections -fdata-sections)
target_link_options(cod2_core_probe PRIVATE
  "SHELL:-s WASM=1"
  "SHELL:-s ENVIRONMENT=web,node"
  "SHELL:-s MODULARIZE=1"
  "SHELL:-s EXPORT_NAME=createCod2Diagnostic"
  "SHELL:-s EXIT_RUNTIME=1"
  "SHELL:-s ASSERTIONS=1"
  "SHELL:-s ALLOW_MEMORY_GROWTH=1"
  "SHELL:-s FILESYSTEM=0"
  "SHELL:-Wl,--gc-sections")
set_target_properties(cod2_core_probe PROPERTIES
  RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/site"
  SUFFIX ".js")
