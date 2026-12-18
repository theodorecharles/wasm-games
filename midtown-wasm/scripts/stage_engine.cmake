# Both engine checkouts stay read-only. Stage C++ only in the build tree.
function(stage_engine engine root output)
    find_program(MIDTOWN_PYTHON python3 REQUIRED NO_CMAKE_FIND_ROOT_PATH)
    set(stage_script "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/stage_engine.py")
    if(engine STREQUAL "open1560")
        file(GLOB_RECURSE tracked CONFIGURE_DEPENDS
            "${root}/code/midtown/*.cpp" "${root}/code/midtown/*.h")
        list(APPEND tracked "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/open1560_startup.py")
        list(APPEND tracked "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/open1560_storage.py")
        list(APPEND tracked "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/open1560_video.py")
        list(APPEND tracked "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/open1560_math.py" "${root}/code/midtown/game.asm")
        # Registry changes trigger regeneration when a new module is enabled.
        file(GLOB units "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/open1560_units/*.py")
        list(FILTER units EXCLUDE REGEX "/test_[^/]+[.]py$")
        list(APPEND tracked ${units})
    else()
        set(tracked "${root}/src/vector/matrix34.h" "${root}/src/vector/matrix34.cpp"
            "${root}/src/vector/matrix44.h" "${root}/src/vector/matrix44.cpp")
    endif()
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${stage_script}" ${tracked})
    execute_process(COMMAND "${MIDTOWN_PYTHON}" -B "${stage_script}" "${engine}" "${root}" "${output}"
        COMMAND_ERROR_IS_FATAL ANY)
endfunction()
