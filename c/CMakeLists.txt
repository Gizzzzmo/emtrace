cmake_minimum_required(VERSION 3.27)

set(EMTRACE_ENABLE_EXAMPLES ON CACHE BOOL "Build examples")
set(EMTRACE_ENABLE_TESTS ON CACHE BOOL "Build tests")
set(EMTRACE_ENABLE_CXX OFF CACHE BOOL "Enable dedicated C++ integration")

set(LANGUAGES C)
if(EMTRACE_ENABLE_CXX)
    list(APPEND LANGUAGES CXX)
endif()
if(NOT EMTRACE_ENABLE_EXAMPLES AND NOT EMTRACE_ENABLE_TESTS)
    set(LANGUAGES "")
endif()

file(READ ${CMAKE_CURRENT_LIST_DIR}/VERSION emtrace_version)
string(STRIP ${emtrace_version} emtrace_version)

project(emtrace LANGUAGES ${LANGUAGES} VERSION ${emtrace_version})

# GNUInstallDirs cannot infer an architecture when examples and tests are disabled.
if(NOT LANGUAGES AND NOT DEFINED CMAKE_INSTALL_LIBDIR)
    set(CMAKE_INSTALL_LIBDIR lib CACHE PATH "Object code libraries")
endif()
include(GNUInstallDirs)

set(EMTRACE_HEADER_ROOT "${CMAKE_CURRENT_LIST_DIR}")
include("${CMAKE_CURRENT_LIST_DIR}/cmake/protect_headers.cmake")
add_custom_target(
    emtrace_protect_headers
    ALL
    COMMAND
        ${CMAKE_COMMAND} "-DEMTRACE_HEADER_ROOT=${CMAKE_CURRENT_LIST_DIR}" -P
        "${CMAKE_CURRENT_LIST_DIR}/cmake/protect_headers.cmake"
    COMMENT "Protecting generated emtrace headers"
    VERBATIM
)

find_package(Python3 3.9 COMPONENTS Interpreter QUIET)
if(Python3_Interpreter_FOUND)
    add_custom_target(
        emtrace_generate_headers
        ALL
        COMMAND ${Python3_EXECUTABLE} "${CMAKE_CURRENT_LIST_DIR}/header-generator/build_macro.py"
        COMMAND
            ${Python3_EXECUTABLE} "${CMAKE_CURRENT_LIST_DIR}/header-generator/build_macro.py" --cpp
        COMMENT "Checking generated emtrace headers"
        VERBATIM
    )
    add_dependencies(emtrace_generate_headers emtrace_protect_headers)
else()
    message(
        WARNING
        "Python3 3.9 or newer not found: emtrace headers will not be regenerated at build time; installation requires Python3"
    )
endif()

if(EMTRACE_ENABLE_CXX)
    if(NOT DEFINED CMAKE_CXX_STANDARD)
        set(CMAKE_CXX_STANDARD 20)
    endif()
    if(CMAKE_CXX_STANDARD LESS 20)
        message(
            FATAL_ERROR
            "CMAKE_CXX_STANDARD must be 20 or higher to enable dedicated C++ implementation"
        )
    endif()
    set(CMAKE_CXX_STANDARD_REQUIRED ON)
endif()

set(headers ./include/c/include/emtrace/emtrace.h)
set(base_dirs ./include/c/include)
if(EMTRACE_ENABLE_CXX)
    list(APPEND headers ./include/cxx/include/emtrace/emtrace.hpp)
    list(APPEND base_dirs ./include/cxx/include)
endif()

add_library(emtrace INTERFACE)
add_dependencies(emtrace emtrace_protect_headers)
if(TARGET emtrace_generate_headers)
    add_dependencies(emtrace emtrace_generate_headers)
endif()
target_sources(emtrace PUBLIC FILE_SET HEADERS BASE_DIRS ${base_dirs} FILES ${headers})
target_include_directories(
    emtrace
    INTERFACE
        $<BUILD_INTERFACE:${CMAKE_CURRENT_LIST_DIR}/include/c/include>
        $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>
)
if(EMTRACE_ENABLE_CXX)
    target_include_directories(
        emtrace
        INTERFACE $<BUILD_INTERFACE:${CMAKE_CURRENT_LIST_DIR}/include/cxx/include>
    )
endif()

add_library(emtrace::emtrace ALIAS emtrace)

configure_file(
    "${CMAKE_CURRENT_LIST_DIR}/cmake/install_headers.cmake.in"
    "${CMAKE_CURRENT_BINARY_DIR}/install_headers.cmake"
    @ONLY
)
configure_file(
    "${CMAKE_CURRENT_LIST_DIR}/cmake/install_release_headers.cmake.in"
    "${CMAKE_CURRENT_BINARY_DIR}/install_release_headers.cmake"
    @ONLY
)
# Generate before installing anything, including when cmake --install skips the build.
install(SCRIPT "${CMAKE_CURRENT_BINARY_DIR}/install_headers.cmake")
install(
    TARGETS emtrace
    EXPORT emtrace_exports
    FILE_SET HEADERS DESTINATION ${CMAKE_INSTALL_INCLUDEDIR}
)
# Replace the development file-set copies with their licensed release equivalents.
install(SCRIPT "${CMAKE_CURRENT_BINARY_DIR}/install_release_headers.cmake")

# some of the examples are end-to-end tests that are consumed by ../tests/test_emtrace.py
if(EMTRACE_ENABLE_EXAMPLES OR EMTRACE_ENABLE_TESTS)
    add_subdirectory(examples)
endif()

if(EMTRACE_ENABLE_TESTS)
    enable_testing()
    add_subdirectory(test)
endif()

if(
    PROJECT_IS_TOP_LEVEL
    AND CMAKE_EXPORT_COMPILE_COMMANDS
    AND NOT ${CMAKE_BINARY_DIR}/compile_commands.json
        STREQUAL
        ${CMAKE_SOURCE_DIR}/build/compile_commands.json
)
    execute_process(
        COMMAND
            ${CMAKE_COMMAND} -E create_symlink ${CMAKE_BINARY_DIR}/compile_commands.json
            ${CMAKE_SOURCE_DIR}/build/compile_commands.json
    )
    write_file(${CMAKE_SOURCE_DIR}/build/.build_dir ${CMAKE_BINARY_DIR})
endif()

include(CMakePackageConfigHelpers)
install(
    EXPORT emtrace_exports
    FILE emtrace-config.cmake
    DESTINATION ${CMAKE_INSTALL_LIBDIR}/cmake/emtrace
    NAMESPACE emtrace::
)

write_basic_package_version_file(
    "emtrace-config-version.cmake"
    VERSION ${PROJECT_VERSION}
    COMPATIBILITY AnyNewerVersion
)

install(
    FILES "${CMAKE_CURRENT_BINARY_DIR}/emtrace-config-version.cmake"
    DESTINATION "${CMAKE_INSTALL_LIBDIR}/cmake/emtrace"
)
