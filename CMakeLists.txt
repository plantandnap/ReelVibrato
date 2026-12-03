cmake_minimum_required(VERSION 3.22)

# macOS: build a universal (Apple Silicon + Intel) binary. Must be set before project().
if(APPLE)
    set(CMAKE_OSX_ARCHITECTURES "arm64;x86_64" CACHE STRING "Build architectures for macOS")
    set(CMAKE_OSX_DEPLOYMENT_TARGET "10.13" CACHE STRING "Minimum macOS version")
endif()

project(ReelVibrato VERSION 1.0.0 LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

# Windows: static runtime so the plug-in doesn't need the VC++ redistributable installed.
if(MSVC)
    set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
endif()

option(RV_COPY_AFTER_BUILD "Copy the VST3 into the system plug-in folder after building" OFF)

# ------------------------------------------------------------------------------------------------
# JUCE (downloaded automatically on first configure; pinned to a known-good release)
# To use a copy you already have:  cmake -DFETCHCONTENT_SOURCE_DIR_JUCE=/path/to/JUCE ...
# ------------------------------------------------------------------------------------------------
include(FetchContent)
FetchContent_Declare(
    JUCE
    GIT_REPOSITORY https://github.com/juce-framework/JUCE.git
    GIT_TAG        8.0.4
    GIT_SHALLOW    ON)
FetchContent_MakeAvailable(JUCE)

# ------------------------------------------------------------------------------------------------
# Artwork, embedded into the plug-in binary
# ------------------------------------------------------------------------------------------------
juce_add_binary_data(ReelVibratoAssets
    NAMESPACE BinaryData
    HEADER_NAME BinaryData.h
    SOURCES
        Assets/background.jpg
        Assets/reel_left.png
        Assets/reel_right.png
        Assets/reel_overlay.png
        Assets/knob_strip.png
        Assets/lamp_on.png
        Assets/lamp_off.png)
set_target_properties(ReelVibratoAssets PROPERTIES POSITION_INDEPENDENT_CODE ON)

# ------------------------------------------------------------------------------------------------
# The plug-in
# ------------------------------------------------------------------------------------------------
if(RV_COPY_AFTER_BUILD)
    set(_rv_copy TRUE)
else()
    set(_rv_copy FALSE)
endif()

juce_add_plugin(ReelVibrato
    COMPANY_NAME                "Reel Vibrato"
    BUNDLE_ID                   com.reelvibrato.ReelVibrato
    PLUGIN_MANUFACTURER_CODE    Rlvb
    PLUGIN_CODE                 Rvb1
    FORMATS                     VST3
    PRODUCT_NAME                "Reel Vibrato"
    VERSION                     1.0.0
    IS_SYNTH                    FALSE
    NEEDS_MIDI_INPUT            FALSE
    NEEDS_MIDI_OUTPUT           FALSE
    IS_MIDI_EFFECT              FALSE
    VST3_CATEGORIES             Fx Modulation
    COPY_PLUGIN_AFTER_BUILD     ${_rv_copy})

target_sources(ReelVibrato PRIVATE
    Source/PluginProcessor.cpp
    Source/PluginProcessor.h
    Source/PluginEditor.cpp
    Source/PluginEditor.h
    Source/VibratoEngine.h
    Source/GeneratedLayout.h)

target_include_directories(ReelVibrato PRIVATE Source)

target_compile_definitions(ReelVibrato PUBLIC
    JUCE_WEB_BROWSER=0
    JUCE_USE_CURL=0
    JUCE_VST3_CAN_REPLACE_VST2=0)

target_link_libraries(ReelVibrato
    PRIVATE
        ReelVibratoAssets
        juce::juce_audio_processors
        juce::juce_gui_basics
        juce::juce_audio_basics
    PUBLIC
        juce::juce_recommended_config_flags
        juce::juce_recommended_warning_flags)
