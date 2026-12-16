cmake_minimum_required(VERSION 3.16)

project(smart_conference_terminal LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

include(CTest)

add_library(ee401_srp SHARED src/audio/srp.cpp)
target_include_directories(ee401_srp PUBLIC include)
target_compile_definitions(ee401_srp PRIVATE EE401_BUILDING_DSP)
if(MSVC)
    target_compile_options(ee401_srp PRIVATE /W4)
else()
    target_compile_options(ee401_srp PRIVATE -Wall -Wextra -Wpedantic)
endif()
set_target_properties(ee401_srp PROPERTIES CXX_VISIBILITY_PRESET hidden)

option(EE401_PYTHON_TESTS "Run parity and integration tests with project Python dependencies" ON)
if(BUILD_TESTING)
    add_executable(ee401_native_unit tests/unit/srp_native_test.cpp)
    target_link_libraries(ee401_native_unit PRIVATE ee401_srp)
    add_test(NAME ee401_srp_native COMMAND ee401_native_unit)
endif()
if(BUILD_TESTING AND EE401_PYTHON_TESTS)
    find_package(Python3 COMPONENTS Interpreter REQUIRED)
    add_test(NAME ee401_dsp_core
        COMMAND ${CMAKE_COMMAND} -E env
        "PYTHONPATH=${CMAKE_CURRENT_SOURCE_DIR}/python"
        "EE401_SRP_LIB=$<TARGET_FILE:ee401_srp>"
        "${Python3_EXECUTABLE}" -m unittest discover
        -s "${CMAKE_CURRENT_SOURCE_DIR}/tests" -p test_*.py)
endif()
