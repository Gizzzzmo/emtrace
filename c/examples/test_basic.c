#include "test_utils.h"
#include <emtrace/emtrace.h>
#include <stddef.h>

EXPECT_OUTPUT(
    "Hello from the basic test!\n"
    "An integer: 42\n"
    "A string: a string\n"
);

#ifdef TEST_COBS
EMTRACE_MAGIC_COBS(3);
#else
EMTRACE_MAGIC(3);
#endif

int main(void) {
#ifdef _WIN32
    emtrace_init_stdout_win();
#endif
    EMTRACELN("Hello from the basic test!");
    int x = 42;
    EMTRACELN_F("An integer: {}", VAL(int, x));
    const char* s = "a string";
    EMTRACELN_F("A string: {}", STR(s));
    return 0;
}
