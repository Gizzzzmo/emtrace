foreach(
    header
    IN
    ITEMS
        "${EMTRACE_HEADER_ROOT}/include/c/include/emtrace/emtrace.h"
        "${EMTRACE_HEADER_ROOT}/include/cxx/include/emtrace/emtrace.hpp"
)
    if(EXISTS "${header}")
        file(CHMOD "${header}" PERMISSIONS OWNER_READ GROUP_READ WORLD_READ)
    endif()
endforeach()
