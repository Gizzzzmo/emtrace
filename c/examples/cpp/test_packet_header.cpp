#include "test_utils.h"
#include <cstdint>
#include <emtrace/emtrace.hpp>
#include <tuple>

EXPECT_OUTPUT(
    "[001 cpp] literal {not a placeholder}\n"
    "[002 cpp] indexed: second=20, first=10\n"
    "[003 cpp] c-style: 99 ok\n"
    "[004 cpp] part1 part2 part3\n"
    "[007 cpp] line1\n"
    "line2\n"
);

#ifdef TEST_COBS
MTRACE_MAGIC(
    emt::with_header<"[{:03d} {}] ">(
        [seq = std::uint32_t{0}]() mutable -> std::tuple<std::uint32_t, const char*> {
            return {++seq, "cpp"};
        },
        emt::Cobs<>{}
    )
);
#else
MTRACE_MAGIC(
    emt::with_header<"[{:03d} {}] ">(
        [seq = std::uint32_t{0}]() mutable -> std::tuple<std::uint32_t, const char*> {
            return {++seq, "cpp"};
        }
    )
);
#endif

auto main() -> int {
#ifdef _WIN32
    emt::init_stdout_win();
#endif
    // 1. EMT_NO_FORMAT trace works independently of the Python-formatted packet header.
    MTRACELN("literal {not a placeholder}");

    // 2. Indexed placeholders {0}/{1} still index the trace's own arguments.
    MTRACELN("indexed: second={1}, first={0}", 10, 20);

    // 3. C-style printf formatter works independently of the packet header.
    const char* status = "ok";
    MTRACELN("c-style: %d %s", 99, status, emt::opt_c_style_fmt);

    // 4. Partial-line traces: default 'line' mode only prepends header on fresh lines.
    MTRACE("part1 ");
    MTRACE("part2 ");
    MTRACELN("part3");

    // 5. Multi-line trace: header is prepended once at the start.
    MTRACELN("line1\nline2");

    return 0;
}
