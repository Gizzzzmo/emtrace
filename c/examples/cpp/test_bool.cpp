#include "test_utils.h"
#include <emtrace/emtrace.hpp>

EXPECT_OUTPUT(
    "True False\n"
    "True False\n"
);

MTRACE_MAGIC(CPP_TEST_SINK);

auto main() -> int {
#ifdef _WIN32
    emt::init_stdout_win();
#endif

    MTRACELN("{} {}", true, false);
    MTRACELN("%r %r", true, false, emt::opt_c_style_fmt);

    return 0;
}
