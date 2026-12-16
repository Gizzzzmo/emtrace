#include "test_utils.h"
#include <emtrace/emtrace.hpp>

MTRACE_MAGIC();

EXPECT_OUTPUT("");

auto main() -> int {
    MTRACE("this isn't going to be visible", emt::opt_no_fmt);
    MTRACELN("neither is this, or any of the format arguments {} {} %d %d", 1, emt::opt_no_fmt);

    return 0;
}
