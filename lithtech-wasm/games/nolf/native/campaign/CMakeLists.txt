cmake_minimum_required(VERSION 3.20)
if(CMAKE_CURRENT_SOURCE_DIR STREQUAL CMAKE_CURRENT_BINARY_DIR)
  message(FATAL_ERROR "Select a private out-of-source build directory for generated owner routines.")
endif()
project(nolf_campaign LANGUAGES CXX)
include(CTest)
find_package(Python3 REQUIRED COMPONENTS Interpreter)
set(NOLF_SOURCE "${CMAKE_CURRENT_SOURCE_DIR}/../../vendor/lithtech" CACHE PATH "Pinned owner source checkout")
set(NOLF_SDK "" CACHE PATH "Optional restored NOLF 1.003 source release")
set(sdk_args "")
if(NOLF_SDK)
  list(APPEND sdk_args --sdk "${NOLF_SDK}")
endif()
add_custom_target(nolf_prepare_campaign
  COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/prepare.py"
    --lithtech "${NOLF_SOURCE}" ${sdk_args} --output "${CMAKE_CURRENT_BINARY_DIR}"
  BYPRODUCTS "${CMAKE_CURRENT_BINARY_DIR}/lt2_defs.inc" "${CMAKE_CURRENT_BINARY_DIR}/lt2_methods.inc"
    "${CMAKE_CURRENT_BINARY_DIR}/lt2_movers.inc"
    "${CMAKE_CURRENT_BINARY_DIR}/lt2_keyframer.inc"
  VERBATIM)
add_library(nolf_campaign STATIC runtime.cpp movers.cpp objects_v66.cpp missions.cpp ../world_v66.cpp
  localization.cpp credit_cards.cpp credit_raster.cpp sound.cpp sound_fx.cpp music.cpp cinematic_timeline.cpp keyframer.cpp actor_routes.cpp
  actor_animation.cpp actor_activation.cpp navigation.cpp scene.cpp volumes.cpp event_counters.cpp intelligence.cpp
  abc_rig.cpp abc_motion.cpp abc_mesh.cpp abc_material.cpp abc_clips.cpp actor_models.cpp actor_light.cpp
  dls_bank.cpp dmusic_segment.cpp dmusic_style.cpp dmusic_schedule.cpp dmusic_stream.cpp
  preview_renderer.cpp preview_camera.cpp intelligence_renderer.cpp ../world_render.cpp ../lith_image.cpp)
add_dependencies(nolf_campaign nolf_prepare_campaign)
target_include_directories(nolf_campaign PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}" PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
target_compile_features(nolf_campaign PUBLIC cxx_std_17)
target_compile_options(nolf_campaign PRIVATE -Wno-write-strings)
if(EMSCRIPTEN)
  add_executable(nolf_campaign_module module.cpp ../lith_rez.cpp)
  target_link_libraries(nolf_campaign_module PRIVATE nolf_campaign)
  target_link_options(nolf_campaign_module PRIVATE
    --no-entry
    -lidbfs.js
    "-sALLOW_MEMORY_GROWTH=1"
    "-sSTACK_SIZE=1048576"
    "-sMODULARIZE=1"
    "-sEXPORT_ES6=1"
    "-sEXPORT_NAME=createNolfCampaign"
    "-sENVIRONMENT=node,web"
    "-sEXPORTED_FUNCTIONS=['_malloc','_free']"
    "-sEXPORTED_RUNTIME_METHODS=['FS','HEAPU8','UTF8ToString','stringToNewUTF8']"
    "-sFORCE_FILESYSTEM=1")
  set_target_properties(nolf_campaign_module PROPERTIES OUTPUT_NAME nolf-campaign SUFFIX ".mjs")
endif()
if(BUILD_TESTING AND NOT EMSCRIPTEN)
  add_executable(nolf_campaign_test test.cpp ../lith_rez.cpp)
  target_link_libraries(nolf_campaign_test PRIVATE nolf_campaign)
  add_test(NAME nolf_campaign COMMAND nolf_campaign_test)
endif()
