#include "test_framework.h"
#include "test_suites.h"
#include "test_utils.h"

#include <emtrace/emtrace.h>

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

typedef struct {
    test_buffer_t* buffer;
    uint32_t seq;
} header_test_ctx_t;

static void header_begin(const void* info, emt_size_t total_size, void* extra_arg) {
    (void) info;
    (void) total_size;
    header_test_ctx_t* hctx = (header_test_ctx_t*) extra_arg;
    // Use `const` instead of `EMT_DEFAULT_META_SEC_ATTR` so this unit test does not emit a
    // standalone .emtmeta section into the c_tests binary.
    EMT_PACKET_HEADER_F(
        const, EMT_PY_FORMAT, to_buffer, hctx->buffer, "[{:04d} {}] ", VAL(uint32_t, hctx->seq++),
        STR("hdr")
    );
}

static void header_out(const void* data, emt_size_t size, void* extra_arg) {
    header_test_ctx_t* hctx = (header_test_ctx_t*) extra_arg;
    to_buffer(data, size, hctx->buffer);
}

static void header_ptr(
    const void* ptr,
    void (*out)(const void* data, emt_size_t size, void* extra_arg),
    void* extra_arg
) {
    serialize_pointer(ptr, out, extra_arg);
}

static void header_finish(const void* info, emt_size_t total_size, void* extra_arg) {
    (void) info;
    (void) total_size;
    (void) extra_arg;
}

static bool test_magic_v3_flags(test_context_t* ctx) {
    const emt_magic_t plain = EMT_MAGIC(EMT_ENCODING_NONE, 3, 8, EMT_PTR_ENCODING_MGIC_DELTA);
    TEST_ASSERT_EQ(ctx, plain.framing[8], 3U, "MGIC major version should be 3");
    TEST_ASSERT_EQ(ctx, plain.framing[9], 0U, "MGIC minor version should be 0");
    TEST_ASSERT_EQ(ctx, plain.record_size, sizeof(emt_magic_t), "MGIC record size should match");
    TEST_ASSERT_EQ(ctx, plain.meta[36], 0U, "EMT_MAGIC flags byte should default to 0");

    const emt_magic_t with_hdr = EMT_MAGIC_FLAGS(
        EMT_ENCODING_COBS, 3, 8, EMT_PTR_ENCODING_MGIC_DELTA, EMT_MAGIC_FLAG_PACKET_HEADER
    );
    TEST_ASSERT_EQ(ctx, with_hdr.framing[8], 3U, "MGIC major version should be 3");
    TEST_ASSERT_EQ(ctx, with_hdr.meta[34], EMT_ENCODING_COBS, "encoding id should match");
    TEST_ASSERT_EQ(
        ctx, with_hdr.meta[36], EMT_MAGIC_FLAG_PACKET_HEADER,
        "EMT_MAGIC_FLAGS should record the packet header flag"
    );

    return true;
}

static bool test_packet_header_wire_order_and_values(test_context_t* ctx) {
    uint8_t raw[128];
    test_buffer_t buffer = {.data = raw, .capacity = sizeof(raw), .size = 0};
    header_test_ctx_t hctx = {.buffer = &buffer, .seq = 7};

    EMT_TRACE_F(
        const, EMT_PY_FORMAT, header_out, header_ptr, header_begin, header_finish, (&hctx), "",
        "v={}", VAL(int32_t, -42)
    );

    // Expected wire order: [uint32_t seq=7] ["hdr\0"] [emt_ptr_t] [int32_t -42]
    const size_t expected_size = sizeof(uint32_t) + 4U + sizeof(emt_ptr_t) + sizeof(int32_t);
    TEST_ASSERT_EQ(
        ctx, buffer.size, expected_size, "packet size should include header + ptr + arg"
    );

    uint32_t out_seq = 0;
    memcpy(&out_seq, buffer.data, sizeof(out_seq));
    TEST_ASSERT_EQ(ctx, out_seq, 7U, "first header arg should be seq=7");

    TEST_ASSERT(
        ctx, memcmp(buffer.data + sizeof(uint32_t), "hdr", 4) == 0,
        "second header arg should be null-terminated 'hdr'"
    );

    int32_t out_val = 0;
    memcpy(&out_val, buffer.data + sizeof(uint32_t) + 4U + sizeof(emt_ptr_t), sizeof(out_val));
    TEST_ASSERT_EQ(ctx, out_val, -42, "trace arg should follow record pointer");
    TEST_ASSERT_EQ(ctx, hctx.seq, 8U, "header sequence counter should have incremented");

    return true;
}

static bool test_packet_header_zero_args(test_context_t* ctx) {
    uint8_t raw[32];
    test_buffer_t buffer = {.data = raw, .capacity = sizeof(raw), .size = 0};

    EMT_PACKET_HEADER(const, EMT_NO_FORMAT, to_buffer, &buffer, "[STATIC] ");
    TEST_ASSERT_EQ(ctx, buffer.size, 0U, "zero-arg packet header should emit 0 runtime bytes");

    return true;
}

#define VAL 99
#define STR "macro"

static bool test_packet_header_macro_collision_resistance(test_context_t* ctx) {
    uint8_t raw[64];
    test_buffer_t buffer = {.data = raw, .capacity = sizeof(raw), .size = 0};

    EMT_PACKET_HEADER_F(
        const, EMT_PY_FORMAT, to_buffer, &buffer, "[{} {}] ", VAL(int32_t, VAL), STR(STR)
    );

    const size_t expected = sizeof(int32_t) + strlen("macro") + 1U;
    TEST_ASSERT_EQ(ctx, buffer.size, expected, "colliding VAL/STR macros should still expand args");

    int32_t out_val = 0;
    memcpy(&out_val, buffer.data, sizeof(out_val));
    TEST_ASSERT_EQ(ctx, out_val, 99, "inner VAL macro should expand to 99");
    TEST_ASSERT(
        ctx, strcmp((const char*) (buffer.data + sizeof(int32_t)), "macro") == 0,
        "inner STR macro should expand to 'macro'"
    );

    return true;
}

#undef VAL
#undef STR

test_fn_t* emt_get_packet_header_tests(size_t* count) {
    static test_fn_t tests[] = {
        test_magic_v3_flags,
        test_packet_header_wire_order_and_values,
        test_packet_header_zero_args,
        test_packet_header_macro_collision_resistance,
    };
    *count = sizeof(tests) / sizeof(tests[0]);
    return tests;
}
