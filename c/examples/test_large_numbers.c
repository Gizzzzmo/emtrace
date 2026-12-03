#include "test_utils.h"
#include <emtrace/emtrace.h>
#include <limits.h>
#include <stddef.h>
#include <stdint.h>

EXPECT_OUTPUT(
    "Large integers:\n"
    "int64_t max: 9223372036854775807\n"
    "uint64_t max: 18446744073709551615\n"
    "int64_t min: -9223372036854775808\n"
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

    EMTRACELN("Large integers:");

    // Test maximum 64-bit signed integer
    int64_t max_i64 = INT64_MAX; // 9223372036854775807
    EMTRACELN_F("int64_t max: {}", VAL(int64_t, max_i64));

    // Test maximum 64-bit unsigned integer
    uint64_t max_u64 = UINT64_MAX; // 18446744073709551615
    EMTRACELN_F("uint64_t max: {}", VAL(uint64_t, max_u64));

    // Test minimum 64-bit signed integer
    int64_t min_i64 = INT64_MIN; // -9223372036854775808
    EMTRACELN_F("int64_t min: {}", VAL(int64_t, min_i64));

    return 0;
}
