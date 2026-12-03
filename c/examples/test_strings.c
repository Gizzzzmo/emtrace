#include "test_utils.h"
#include <emtrace/emtrace.h>
#include <stddef.h>

EXPECT_OUTPUT(
    "Hello, World!\n"
    "Empty string: \n"
    "Unicode: 😀✅©\n"
    "Long string: first second third\n"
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

    // Test basic string
    EMTRACELN("Hello, World!");

    // Test empty string
    EMTRACE("Empty string: ");
    EMTRACELN("");

    // Test unicode strings
    const char* emoji_smile = "😀";
    const char* emoji_check = "✅";
    const char* copyright = "©";

    EMTRACE_F("Unicode: {}{}{}\n", STR(emoji_smile), STR(emoji_check), STR(copyright));

    // Test multiple strings
    const char* long_string = "first second third";

    EMTRACE("Long string: ");
    EMTRACE_F("{}\n", STR(long_string));

    return 0;
}
