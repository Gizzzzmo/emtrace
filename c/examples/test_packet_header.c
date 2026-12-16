#include "test_utils.h"
#include <emtrace/emtrace.h>
#include <stddef.h>
#include <stdint.h>

EXPECT_OUTPUT(
    "[001 c] literal {not a placeholder}\n"
    "[002 c] indexed: second=20, first=10\n"
    "[003 c] c-style: 99 ok\n"
    "[004 c] part1 part2 part3\n"
    "[007 c] line1\n"
    "line2\n"
);

static uint32_t next_seq(void) {
    static uint32_t seq = 0;
    return ++seq;
}

#ifdef TEST_COBS
EMTRACE_MAGIC_COBS_HEADER_F("[{:03d} {}] ", VAL(uint32_t, next_seq()), STR("c"));
#else
EMTRACE_MAGIC_HEADER_F("[{:03d} {}] ", VAL(uint32_t, next_seq()), STR("c"));
#endif

int main(void) {
#ifdef _WIN32
    emtrace_init_stdout_win();
#endif
    // 1. The formatting of any specific log invocation works independently of the Python-formatted
    // packet header.
    EMTRACELN("literal {not a placeholder}");

    // 2. Indexed placeholders {0}/{1} still index the trace's own arguments.
    EMTRACELN_F("indexed: second={1}, first={0}", VAL(int, 10), VAL(int, 20));

    // 3. C-style printf formatter works independently of the packet header.
    EMT_TRACE_F(
        EMT_DEFAULT_ATTR, EMT_C_STYLE_FORMAT, emt_default_out, emt_default_serialize_pointer,
        emt_default_begin, emt_default_finish, NULL, "\n", "c-style: %d %s", VAL(int, 99), STR("ok")
    );

    // 4. Partial-line traces: default 'line' mode only prepends header on fresh lines.
    EMTRACE("part1 ");
    EMTRACE("part2 ");
    EMTRACELN("part3");

    // 5. Multi-line trace: header is prepended once at the start.
    EMTRACELN("line1\nline2");

    return 0;
}
