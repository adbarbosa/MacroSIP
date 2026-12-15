# SPDX-License-Identifier: GPL-3.0-only
cmake_minimum_required(VERSION 3.28)
project(MacroSipNativeTests LANGUAGES C CXX)
find_package(Pj 2.18 EXACT CONFIG REQUIRED)
enable_testing()
add_executable(macrosip_audio_test audio_test.c)
add_executable(macrosip_registration_test registration_test.c ../audio.c)
foreach(test_target IN ITEMS macrosip_audio_test macrosip_registration_test)
    target_compile_features(${test_target} PRIVATE c_std_11)
    target_link_libraries(${test_target} PRIVATE Pj::pjsua-lib)
    if(MSVC)
        target_compile_definitions(${test_target} PRIVATE _WIN32_WINNT=0x0A00)
        target_compile_options(${test_target} PRIVATE /utf-8)
    endif()
endforeach()
add_test(NAME audio_policy_and_completions COMMAND macrosip_audio_test)
add_test(NAME account_replacement_and_withdrawal COMMAND macrosip_registration_test)

if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
    add_executable(macrosip_capture_test alsa_capture_test.c)
    target_compile_features(macrosip_capture_test PRIVATE c_std_11)
    target_link_libraries(macrosip_capture_test PRIVATE Pj::pjmedia-audiodev ALSA::ALSA)
    target_link_options(macrosip_capture_test PRIVATE
        "LINKER:--wrap=snd_pcm_readi" "LINKER:--wrap=snd_pcm_nonblock")
    # ALSA's name enumeration looks up ctl.hw for each visible card.
    # Only the test's null PCM is exposed for audio.
    file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/capture.conf" [=[
ctl.hw { @args [ CARD ] @args.CARD { type string default "0" } type hw card $CARD }
defaults.namehint.showall on
pcm.macrosip { type null hint { show on description "MacroSIP capture test" } }
]=])
    add_test(NAME alsa_capture_release COMMAND macrosip_capture_test)
    set_tests_properties(alsa_capture_release PROPERTIES
        ENVIRONMENT "ALSA_CONFIG_PATH=${CMAKE_CURRENT_BINARY_DIR}/capture.conf"
        TIMEOUT 5)
endif()
