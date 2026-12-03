#include "test_utils.h"
#include <emtrace/emtrace.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

EXPECT_OUTPUT(
    "Mixed types: 42 3.140000104904175 True\n"
    "Complex format: Value=100, Active=False, Ratio=0.5\n"
    "Numbers: \x01 \x02 \x03 \x04 \x05\n"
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

    // Test mixing different types in one trace
    int int_val = 42;
    float float_val = 3.140000104904175F; // Use exact expected value
    bool bool_val = true;

    EMTRACELN_F(
        "Mixed types: {} {} {}", VAL(int, int_val), VAL(float, float_val), VAL(bool, bool_val)
    );

    // Test more complex formatting
    int complex_int = 100;
    bool complex_bool = false;
    double complex_double = 0.5;

    EMTRACELN_F(
        "Complex format: Value={}, Active={}, Ratio={}", VAL(int, complex_int),
        VAL(bool, complex_bool), VAL(double, complex_double)
    );

    // Test multiple same-type values (uint8_t shows as characters, not numbers)
    uint8_t n1 = 1;
    uint8_t n2 = 2;
    uint8_t n3 = 3;
    uint8_t n4 = 4;
    uint8_t n5 = 5;

    EMTRACELN_F(
        "Numbers: {} {} {} {} {}", VAL(uint8_t, n1), VAL(uint8_t, n2), VAL(uint8_t, n3),
        VAL(uint8_t, n4), VAL(uint8_t, n5)
    );

    return 0;
}
