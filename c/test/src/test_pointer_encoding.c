#include "test_framework.h"
#include "test_suites.h"
#include "test_utils.h"

#include <emtrace/emtrace.h>

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

static bool test_absolute_pointer_serialization(test_context_t* ctx) {
    uint8_t raw[32];
    test_buffer_t buffer = {.data = raw, .capacity = sizeof(raw), .size = 0};
    uint8_t target[8] = {0};

    const emt_size_t ptr_width = sizeof(emt_ptr_t);
    const unsigned char alignment_power = 3;
    emt_out_pointer(
        target, &target, ptr_width, alignment_power, EMT_PTR_ENCODING_ABSOLUTE, to_buffer, &buffer
    );

    const emt_ptr_t shifted = ((emt_ptr_t) (uintptr_t) target) >> alignment_power;
    TEST_ASSERT_EQ(ctx, buffer.size, ptr_width, "absolute pointer width should match ptr_width");
    for (emt_size_t i = 0; i < ptr_width; i++) {
        TEST_ASSERT_EQ(
            ctx, buffer.data[i], (uint8_t) (shifted >> (i * 8)),
            "absolute pointer should be little-endian"
        );
    }

    return true;
}

static bool test_mgic_delta_positive_and_negative(test_context_t* ctx) {
    uint8_t raw[16];
    test_buffer_t buffer = {.data = raw, .capacity = sizeof(raw), .size = 0};
    uint8_t target[256] = {0};

    const void* mgic = &target[128];
    const void* positive = &target[228];
    const void* negative = &target[28];

    emt_out_pointer(
        positive, mgic, sizeof(emt_ptr_t), 0, EMT_PTR_ENCODING_MGIC_DELTA, to_buffer, &buffer
    );
    TEST_ASSERT_EQ(ctx, buffer.size, 2U, "positive delta 100 should be a two-byte varint");
    TEST_ASSERT_EQ(ctx, buffer.data[0], 200U, "zigzag(100) = 200");
    TEST_ASSERT_EQ(ctx, buffer.data[1], 1U, "second varint byte should be one");

    buffer.size = 0;
    emt_out_pointer(
        negative, mgic, sizeof(emt_ptr_t), 0, EMT_PTR_ENCODING_MGIC_DELTA, to_buffer, &buffer
    );
    TEST_ASSERT_EQ(ctx, buffer.size, 2U, "negative delta -100 should be a two-byte varint");
    TEST_ASSERT_EQ(ctx, buffer.data[0], 199U, "zigzag(-100) = 199");
    TEST_ASSERT_EQ(ctx, buffer.data[1], 1U, "second varint byte should be one");

    return true;
}

static bool test_mgic_delta_applies_alignment_shift(test_context_t* ctx) {
    uint8_t raw[16];
    test_buffer_t buffer = {.data = raw, .capacity = sizeof(raw), .size = 0};

    const void* mgic = (const void*) (uintptr_t) 0x1000;
    const void* record = (const void*) (uintptr_t) 0x1100;

    emt_out_pointer(
        record, mgic, sizeof(emt_ptr_t), 8, EMT_PTR_ENCODING_MGIC_DELTA, to_buffer, &buffer
    );

    TEST_ASSERT_EQ(ctx, buffer.size, 1U, "aligned delta should fit in one varint byte");
    TEST_ASSERT_EQ(ctx, buffer.data[0], 2U, "256 >> 8 = 1, zigzag(1) = 2");

    return true;
}

test_fn_t* emt_get_pointer_encoding_tests(size_t* count) {
    static test_fn_t tests[] = {
        test_absolute_pointer_serialization,
        test_mgic_delta_positive_and_negative,
        test_mgic_delta_applies_alignment_shift,
    };
    *count = sizeof(tests) / sizeof(tests[0]);
    return tests;
}
