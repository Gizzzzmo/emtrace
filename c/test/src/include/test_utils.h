#ifndef TEST_UTILS_H
#define TEST_UTILS_H

#include "emtrace/emtrace.h"
#include <stddef.h>
#include <stdint.h>
#include <string.h>

// A simple buffer to capture trace output
typedef struct {
    uint8_t* data;
    size_t capacity;
    size_t size;
} test_buffer_t;

// The custom output function that writes to our buffer
static inline void to_buffer(const void* data, size_t size, void* extra_arg) {
    test_buffer_t* buffer = (test_buffer_t*) extra_arg;
    if (buffer->size + size > buffer->capacity) {
        // For simplicity, we'll just fail if the buffer is too small.
        return;
    }
    memcpy(buffer->data + buffer->size, data, size);
    buffer->size += size;
}

// Raw-byte tests use the absolute pointer encoding; end-to-end examples exercise the default
// MGIC-delta encoding through the parser.
static inline void serialize_pointer(
    const void* ptr, void (*out)(const void* data, size_t size, void* extra_arg), void* extra_arg
) {
    emt_ptr_t serialized_pointer = (emt_ptr_t) (uintptr_t) ptr;
    out(&serialized_pointer, sizeof(serialized_pointer), extra_arg);
}

#define DUMMY(a, b, c)

#define EMT_TEST_TRACE(buffer, formatter, str)                                                     \
    EMT_TRACE(const, formatter, to_buffer, serialize_pointer, DUMMY, DUMMY, (&(buffer)), "", str)

#define EMT_TEST_TRACE_F(buffer, formatter, fmt, ...)                                              \
    EMT_TRACE_F_FORWARD(                                                                           \
        const, formatter, to_buffer, serialize_pointer, DUMMY, DUMMY, (&(buffer)), "", fmt,        \
        EMT_ARG_##__VA_ARGS__, EMT_END                                                             \
    )

#endif // TEST_UTILS_H
