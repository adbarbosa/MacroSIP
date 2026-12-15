# SPDX-License-Identifier: GPL-3.0-only
# Swap only the ALSA translation unit after PJPROJECT has defined its targets.
# Keep both the verified checkout and the offline source kit pristine.
function(macrosip_patch_alsa)
    set(original "src/pjmedia-audiodev/alsa_dev.c")
    get_target_property(sources pjmedia-audiodev SOURCES)
    if(NOT original IN_LIST sources)
        message(FATAL_ERROR "Unexpected PJPROJECT ALSA source layout")
    endif()

    set(staging "${CMAKE_BINARY_DIR}/macrosip-alsa")
    set(patch "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/pj-alsa-capture.patch")
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${patch}")
    set(source "${CMAKE_SOURCE_DIR}/pjmedia/${original}")
    configure_file("${source}" "${staging}/alsa_dev.c" COPYONLY)
    execute_process(
        COMMAND git apply --no-index -p4 "${patch}"
        WORKING_DIRECTORY "${staging}"
        COMMAND_ERROR_IS_FATAL ANY
    )
    # git apply can skip paths outside its working directory and still succeed.
    file(SHA256 "${source}" original_hash)
    file(SHA256 "${staging}/alsa_dev.c" staged_hash)
    if(staged_hash STREQUAL original_hash)
        message(FATAL_ERROR "The ALSA capture patch did not apply")
    endif()
    list(REMOVE_ITEM sources "${original}")
    list(APPEND sources "${staging}/alsa_dev.c")
    set_property(TARGET pjmedia-audiodev PROPERTY SOURCES "${sources}")
endfunction()

cmake_language(DEFER CALL macrosip_patch_alsa)
