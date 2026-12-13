#!/usr/bin/env -S cmake -P

cmake_minimum_required(VERSION 3.25.0)

set(profiles_dir ${CMAKE_CURRENT_LIST_DIR}/../profiles)
set(generated_dir ${profiles_dir}/generated)
file(MAKE_DIRECTORY ${generated_dir})

file(GLOB profiles RELATIVE ${profiles_dir} "${profiles_dir}/*.*.json")

set(types "")
foreach(profile ${profiles})
    if(profile MATCHES "^([^.]*)\\.([^.]*)\\.json$")
        if(NOT CMAKE_MATCH_2 IN_LIST types)
            list(APPEND types ${CMAKE_MATCH_2})
        endif()
        list(APPEND ${CMAKE_MATCH_2}_profiles ${CMAKE_MATCH_1})
        if(${CMAKE_MATCH_1}_EXISTS)
            unset(${CMAKE_MATCH_1}_TYPE)
        else()
            set(${CMAKE_MATCH_1}_EXISTS TRUE)
            set(${CMAKE_MATCH_1}_TYPE ${CMAKE_MATCH_2})
        endif()
    endif()
endforeach()

if(NOT DEFINED CMAKE_ARGV3)
    foreach(type ${types})
        if(EXISTS ${generated_dir}/.current_profile_${type})
            file(READ ${generated_dir}/.current_profile_${type} current_profile)
            if(current_profile IN_LIST ${type}_profiles)
                message("${type} profiles:")
            else()
                message("${type} profiles (unknown profile currently selected):")
            endif()
        else()
            message("${type} profiles (none currently selected):")
        endif()
        foreach(profile ${${type}_profiles})
            if(profile STREQUAL current_profile)
                message("  ${profile} (current)")
            else()
                message("  ${profile}")
            endif()
        endforeach()
    endforeach()
    return()
endif()

set(PROFILE ${CMAKE_ARGV3})
if(NOT ${PROFILE}_EXISTS)
    message(FATAL_ERROR "Profile ${PROFILE} does not exist.")
endif()

if(NOT CMAKE_ARGV4)
    if(DEFINED ${PROFILE}_TYPE)
        set(TYPE ${${PROFILE}_TYPE})
    elseif(${PROFILE}_EXISTS)
        message(FATAL_ERROR "Profile ${PROFILE} is not unique. Please specify a type.")
    else()
        message(FATAL_ERROR "Profile ${PROFILE} does not exist.")
    endif()
else()
    set(TYPE ${CMAKE_ARGV4})
endif()

if(NOT TYPE IN_LIST types)
    message(FATAL_ERROR "Profile type ${TYPE} does not exist.")
endif()

if(NOT PROFILE IN_LIST ${TYPE}_profiles)
    message(FATAL_ERROR "Profile ${PROFILE} does not exist for type ${TYPE}.")
endif()

execute_process(
    COMMAND git rev-parse --abbrev-ref HEAD
    OUTPUT_VARIABLE BRANCH_NAME
    RESULT_VARIABLE result
)
if(result)
    message(FATAL_ERROR ${commit_hash})
endif()
string(REPLACE "\n" "" BRANCH_NAME ${BRANCH_NAME})

execute_process(COMMAND git rev-parse HEAD OUTPUT_VARIABLE COMMIT_HASH RESULT_VARIABLE result)

if(result)
    message(FATAL_ERROR ${commit_hash})
endif()
string(REPLACE "\n" "" COMMIT_HASH ${COMMIT_HASH})

if(BRANCH_NAME STREQUAL HEAD)
    set(BUILD_DIR ${COMMIT_HASH})
else()
    set(BUILD_DIR ${BRANCH_NAME})
endif()

message("Switching ${TYPE} to profile ${PROFILE}")

configure_file(${profiles_dir}/${PROFILE}.${TYPE}.json ${profiles_dir}/${TYPE}.json @ONLY)
file(WRITE ${generated_dir}/.current_profile_${TYPE} ${PROFILE})

# Refresh the stable c/build/HEAD link to the build root of the current branch
# (or commit, when HEAD is detached). The target directory is created up front
# so HEAD resolves even before the first configure; on Windows it is needed
# because a junction cannot point to a non-existent directory.
set(build_root ${CMAKE_CURRENT_LIST_DIR}/../build)
set(head_link ${build_root}/HEAD)
set(target_dir ${build_root}/${BUILD_DIR})
file(MAKE_DIRECTORY ${build_root} ${target_dir})

if(WIN32)
    # Use a junction instead of a symlink: no SeCreateSymbolicLinkPrivilege is
    # required. Detection, removal and creation happen in one PowerShell call so
    # they agree on what HEAD currently is.
    cmake_path(NATIVE_PATH head_link head_link_native)
    cmake_path(NATIVE_PATH target_dir target_dir_native)
    execute_process(
        COMMAND
            powershell -NoProfile -ExecutionPolicy Bypass -Command
            "try { $i = [IO.DirectoryInfo]::new('${head_link_native}'); $a = $i.Attributes } catch { $a = $null }; if ($a -band [IO.FileAttributes]::ReparsePoint) { $i.Delete() } elseif ($a -ne $null) { Write-Error '${head_link_native} exists but is not a link; leaving it alone'; exit 1 }; New-Item -ItemType Junction -Path '${head_link_native}' -Target '${target_dir_native}' -ErrorAction Stop | Out-Null"
        RESULT_VARIABLE link_result
        ERROR_VARIABLE link_error
    )
else()
    if(IS_SYMLINK ${head_link})
        # removes the link only, never the directory it points to
        file(REMOVE ${head_link})
        set(create_link TRUE)
    elseif(EXISTS ${head_link})
        message(WARNING "${head_link} exists but is not a symlink; leaving it alone")
    else()
        set(create_link TRUE)
    endif()
    if(create_link)
        # relative target, so the link survives moving the build tree
        file(CREATE_LINK ${BUILD_DIR} ${head_link} SYMBOLIC RESULT link_result)
    endif()
endif()

if(DEFINED link_result AND NOT link_result STREQUAL "0")
    message(WARNING "Could not refresh ${head_link}: ${link_result} ${link_error}")
endif()
