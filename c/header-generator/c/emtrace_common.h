#ifndef EMT_NO_LIBC
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define EMT_OFFSETOF offsetof
#define EMT_STRLEN strlen
typedef size_t emt_size_t;
typedef uintptr_t emt_ptr_t;
#else // not EMT_NO_LIBC

#ifndef EMT_SIZE_T
typedef unsigned long emt_size_t;
#else
typedef EMT_SIZE_T emt_size_t;
#endif // EMT_SIZE_T

#ifndef EMT_PTR_T
typedef emt_size_t emt_ptr_t;
#else
typedef EMT_PTR_T emt_ptr_t;
#endif

#ifndef EMT_STRLEN
static inline emt_size_t emt_strlen(const char* str) {
    emt_size_t len = 0;
    while (*str != '\0') {
        str++;
        len++;
    }
    return len;
}
#define EMT_STRLEN emt_strlen
#endif // EMT_STRLEN

#ifndef EMT_OFFSETOF
#error                                                                                             \
    "With EMT_NO_LIBC you have to supply your own definition of EMT_OFFSETOF before including emtrace.h"
#endif // EMT_OFFSETOF
#endif // EMT_NO_LIBC

// to switch stdout to binary mode in `emtrace_init_stdout_win()`
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif // _WIN32

#ifdef __cplusplus
extern "C" {
#endif

#if (defined(__STDC_VERSION__) && __STDC_VERSION__ >= 202311L) ||                                  \
    (defined(__cplusplus) && __cplusplus >= 201103L)
#define EMT_STATIC_ASSERT(cond, msg) static_assert(cond, msg)
#define EMT_STATIC_ASSERT_INNER(cond, msg) static_assert(cond, msg)
#elif defined(__STDC_VERSION__) && __STDC_VERSION__ >= 201112L
#define EMT_STATIC_ASSERT(cond, msg) _Static_assert(cond, msg)
#define EMT_STATIC_ASSERT_INNER(cond, msg) _Static_assert(cond, msg)
#else
#define EMT_LINE() __LINE__
#define EMT_GLUE(a, b) EMT_GLUE_HELPER(a, b)
#define EMT_GLUE_HELPER(a, b) a##b
#define EMT_STATIC_ASSERT(cond, msg) enum { EMT_GLUE(assert_line_, __LINE__) = 1 / (!!(cond)) }
#define EMT_STATIC_ASSERT_INNER(cond, msg)                                                         \
    do {                                                                                           \
        enum { assert = 1 / (!!(cond)) };                                                          \
    } while (0)
#endif

/// Version of the MGIC record type's layout.
#define EMT_MAGIC_VERSION_MAJOR 3
#define EMT_MAGIC_VERSION_MINOR 0
/// Version of the TRCE record type's layout.
#define EMT_TRACE_VERSION_MAJOR 3
#define EMT_TRACE_VERSION_MINOR 0
/// Version of the PHDR record type's layout.
#define EMT_PACKET_HEADER_VERSION_MAJOR 1
#define EMT_PACKET_HEADER_VERSION_MINOR 0

/// Version of the format of the data output at runtime when emitting a trace
#define EMT_RUNTIME_DATA_TRACE_VERSION_MAJOR 3
#define EMT_RUNTIME_DATA_TRACE_VERSION_MINOR 0

/// Endianness probe value stored in every record (truncated to sizeof(emt_size_t)).
#define EMT_ENDIANNESS_PROBE ((emt_size_t) 0x0706050403020100)

/// MGIC record: 'EMT' prefix (3) + metadata bytes (7) + 'MGIC' type (4).
/// Followed by record_size (emt_size_t), endianness_probe (emt_size_t), meta[37].
///
/// Byte layout of framing[14]:
///   [0..2]  = 'E', 'M', 'T'
///   [3]     = offset from record start to type string      = 10
///   [4]     = offset from record start to record_size      = EMT_OFFSETOF(emt_magic_t,
///   record_size) [5]     = offset from record start to payload          =
///   EMT_OFFSETOF(emt_magic_t, meta) [6]     = offset from record start to endianness probe =
///   EMT_OFFSETOF(emt_magic_t,
///                                                             endianness_probe)
///   [7]     = sizeof(emt_size_t)
///   [8]     = EMT_MAGIC_VERSION_MAJOR
///   [9]     = EMT_MAGIC_VERSION_MINOR
///   [10..13] = 'M', 'G', 'I', 'C'
///
/// Byte layout of meta[37]:
///   [0..31] = 32-byte magic constant
///   [32]    = sizeof(emt_ptr_t)
///   [33]    = EMT_ALIGNMENT_POWER
///   [34]    = stream encoding id
///   [35]    = pointer encoding id
///   [36]    = flags bitmask (bit 0: packet header present)
typedef struct {
    unsigned char framing[14];   ///< 'E','M','T' + 7 metadata bytes + 'M','G','I','C'
    emt_size_t record_size;      ///< total size of this record in bytes
    emt_size_t endianness_probe; ///< endianness probe value
    unsigned char meta[37];      ///< magic(32) + sizeof_emt_ptr_t(1) + alignment_power(1) +
                                 ///<   encoding_id(1) + ptr_encoding_id(1) + flags(1)
} emt_magic_t;

/// In the MGIC record flags byte: every runtime event starts with packet header arguments
/// described by the PHDR record in .emtmeta.
#define EMT_MAGIC_FLAG_PACKET_HEADER ((unsigned char) (1U << 0))

/// In the MGIC record: record pointers are absolute runtime addresses, shifted right.
#define EMT_PTR_ENCODING_ABSOLUTE ((emt_size_t) 1)
/// In the MGIC record: record pointers are MGIC-relative zigzag LEB128 varints.
#define EMT_PTR_ENCODING_MGIC_DELTA ((emt_size_t) 2)

#ifndef EMT_DEFAULT_PTR_ENCODING
#define EMT_DEFAULT_PTR_ENCODING EMT_PTR_ENCODING_MGIC_DELTA
#endif

#ifndef EMT_DEFAULT_PTR_WIDTH
#define EMT_DEFAULT_PTR_WIDTH 3
#endif

/// Writes an unsigned LEB128 varint through *out*.
static inline void emt_out_varint(
    emt_ptr_t value,
    void (*out)(const void* data, emt_size_t size, void* extra_arg),
    void* extra_arg
) {
    unsigned char bytes[sizeof(emt_ptr_t) * 2];
    emt_size_t length = 0;

    do {
        unsigned char byte = (unsigned char) (value & 0x7F);
        value >>= 7;
        if (value != 0) {
            byte |= 0x80;
        }
        bytes[length++] = byte;
    } while (value != 0);

    out(bytes, length, extra_arg);
}

/// Writes a shifted absolute pointer through *out*.
static inline void emt_out_absolute_pointer(
    const void* ptr,
    emt_size_t ptr_width,
    unsigned char alignment_power,
    void (*out)(const void* data, emt_size_t size, void* extra_arg),
    void* extra_arg
) {
    emt_ptr_t shifted = ((emt_ptr_t) ptr) >> alignment_power;
    unsigned char bytes[sizeof(emt_ptr_t)];

    for (emt_size_t i = 0; i < ptr_width; i++) {
        bytes[i] = (unsigned char) (shifted >> (i * 8));
    }

    out(bytes, ptr_width, extra_arg);
}

/// Writes a zigzag LEB128 pointer relative to *mgic* through *out*.
static inline void emt_out_mgic_delta_pointer(
    const void* ptr,
    const void* mgic,
    unsigned char alignment_power,
    void (*out)(const void* data, emt_size_t size, void* extra_arg),
    void* extra_arg
) {
    emt_ptr_t target = ((emt_ptr_t) ptr) >> alignment_power;
    emt_ptr_t base = ((emt_ptr_t) mgic) >> alignment_power;
    emt_ptr_t value = target >= base ? (target - base) << 1 : (((base - target) << 1) - 1);

    emt_out_varint(value, out, extra_arg);
}

/// Writes one record pointer through *out* according to *ptr_encoding*.
static inline void emt_out_pointer(
    const void* ptr,
    const void* mgic,
    emt_size_t ptr_width,
    unsigned char alignment_power,
    unsigned char ptr_encoding,
    void (*out)(const void* data, emt_size_t size, void* extra_arg),
    void* extra_arg
) {
    if (ptr_encoding == EMT_PTR_ENCODING_ABSOLUTE) {
        emt_out_absolute_pointer(ptr, ptr_width, alignment_power, out, extra_arg);
    } else if (ptr_encoding == EMT_PTR_ENCODING_MGIC_DELTA) {
        emt_out_mgic_delta_pointer(ptr, mgic, alignment_power, out, extra_arg);
    }
}

void emt_default_begin(const void* info, emt_size_t total_size, void* extra_arg);
void emt_default_out(const void* data, emt_size_t size, void* extra_arg);
void emt_default_serialize_pointer(
    const void* ptr,
    void (*out)(const void* data, emt_size_t size, void* extra_arg),
    void* extra_arg
);
void emt_default_finish(const void* info, emt_size_t total_size, void* extra_arg);

#ifndef EMT_DEFAULT_ALIGNMENT_POWER
#define EMT_DEFAULT_ALIGNMENT_POWER 8
#define EMT_DEFAULT_ALIGNMENT 256
#else
#ifndef EMT_DEFAULT_ALIGNMENT
#error "custom EMT_DEFAULT_ALIGNMENT_POWER set without accompanying EMT_DEFAULT_ALIGNMENT"
EMT_STATIC_ASSERT(
    (1 << EMT_DEFAULT_ALIGNMENT_POWER) == EMT_DEFAULT_ALIGNMENT,
    "EMT_DEFAULT_ALIGNMENT must be 2^EMT_DEFAULT_ALIGNMENT_POWER"
);
#endif
#endif // not EMT_DEFAULT_ALIGNMENT_POWER

#ifndef EMT_DEFAULT_ALIGN_ATTRIBUTE

#if (defined(__STDC_VERSION__) && __STDC_VERSION__ >= 202311L) ||                                  \
    (defined(__cplusplus) && __cplusplus >= 201103L)
#define EMT_DEFAULT_ALIGN_ATTRIBUTE alignas(EMT_DEFAULT_ALIGNMENT)
#elif defined(__STDC_VERSION__) && __STDC_VERSION__ >= 201112L
#define EMT_DEFAULT_ALIGN_ATTRIBUTE _Alignas(EMT_DEFAULT_ALIGNMENT)
#elif defined(_MSC_VER)
#define EMT_DEFAULT_ALIGN_ATTRIBUTE __declspec(align(EMT_DEFAULT_ALIGNMENT))
#elif defined(__GNUC__) || defined(__clang__)
#define EMT_DEFAULT_ALIGN_ATTRIBUTE __attribute__((aligned(EMT_DEFAULT_ALIGNMENT)))
#endif

#endif // not EMT_DEFAULT_ALIGN_ATTRIBUTE

// The alignment of the magic record is the configured sink's alignment, which in C++ can differ
// from EMT_DEFAULT_ALIGNMENT, so C++ cannot repeat it here. In C the alignment is always
// EMT_DEFAULT_ALIGNMENT, and it has to be on this first declaration: MSVC ignores an alignment
// specifier on a later definition when a prior declaration didn't have one, which would place the
// record at an offset that isn't a multiple of EMT_DEFAULT_ALIGNMENT.
#ifdef __cplusplus
extern const emt_magic_t g_emt_default_magic;
#else
EMT_DEFAULT_ALIGN_ATTRIBUTE extern const emt_magic_t g_emt_default_magic;
#endif

#ifndef EMT_DEFAULT_SEC_ATTR

#if defined(__GNUC__) || defined(__clang__)

#ifdef __APPLE__
#define EMT_DEFAULT_SEC_ATTR __attribute__((used, section(".emtrace,.emtrace"))) const
#else
#define EMT_DEFAULT_SEC_ATTR __attribute__((used, section(".emtrace"))) const
#endif // __APPLE__

#elif defined(_MSC_VER)
#pragma section(".emtrace", read)
#define EMT_DEFAULT_SEC_ATTR __declspec(allocate(".emtrace")) const
#endif

#endif // not EMT_DEFAULT_SEC_ATTR

#if !defined(EMT_DEFAULT_ATTR) && defined(EMT_DEFAULT_ALIGN_ATTRIBUTE) &&                          \
    defined(EMT_DEFAULT_SEC_ATTR)
#define EMT_DEFAULT_ATTR EMT_DEFAULT_ALIGN_ATTRIBUTE EMT_DEFAULT_SEC_ATTR
#endif

#ifndef EMT_DEFAULT_META_SEC_ATTR

#if defined(__GNUC__) || defined(__clang__)
#if defined(__APPLE__)
#define EMT_DEFAULT_META_SEC_ATTR __attribute__((used, section(".emtmeta,.emtmeta"))) const
#elif defined(__ELF__) && defined(__has_attribute)
#if __has_attribute(retain)
#define EMT_DEFAULT_META_SEC_ATTR __attribute__((used, retain, section(".emtmeta"))) const
#else
#define EMT_DEFAULT_META_SEC_ATTR __attribute__((used, section(".emtmeta"))) const
#endif
#else
#define EMT_DEFAULT_META_SEC_ATTR __attribute__((used, section(".emtmeta"))) const
#endif
#elif defined(_MSC_VER)
#pragma section(".emtmeta", read)
#define EMT_DEFAULT_META_SEC_ATTR __declspec(allocate(".emtmeta")) const
#endif

#endif // not EMT_DEFAULT_META_SEC_ATTR

// from C23 and C++11 onwards we can use enum class with fixed underlying types instead of macros
#if (defined(__STDC_VERSION__) && __STDC_VERSION__ >= 202311L) ||                                  \
    (defined(__cplusplus) && __cplusplus >= 201103L)
enum : emt_size_t {
    // In the TRCE record format info, per-argument flag indicating whether dynamically sized data
    // is static (fixed size), null-terminated, or length-prefixed.
    EMT_FLAG_STATIC = 0,          ///< associated bytes have a fixed size
    EMT_FLAG_NULL_TERMINATED = 1, ///< associated bytes are variable in length and null-terminated
    EMT_FLAG_LENGTH_PREFIXED = 2, ///< associated bytes are variable in length, prefixed by a
                                  ///< emt_size_t element count in the output stream

    // In the TRCE record format info, signals what formatter to use.
    EMT_PY_FORMAT = 0,      ///< Use python's str.format function for formatting.
    EMT_RAW_FORMAT = 1,     ///< Do not use any formatter; print the string as-is. All additional
                            ///< arguments are discarded.
    EMT_C_STYLE_FORMAT = 2, ///< Use python's C-style formatter
    EMT_NO_FORMAT = 3,      ///< Print nothing

    // In the MGIC record, signals what encoding is used (if any).
    // This is just a signal for the parser to know how to decode the bytestream.
    // You need to make sure that your output function actually encodes the data accordingly.
    EMT_ENCODING_NONE = 0,
    EMT_ENCODING_COBS = 1,
    EMT_ENCODING_COBS_PASSTHROUGH = 2,
};
#else

/// In TRCE record format info: associated bytes have a fixed size.
#define EMT_FLAG_STATIC ((emt_size_t) 0)
/// In TRCE record format info: associated bytes are variable in length and null-terminated.
#define EMT_FLAG_NULL_TERMINATED ((emt_size_t) 1)
/// In TRCE record format info: associated bytes are variable in length, prefixed by a emt_size_t
/// element count in the output stream.
#define EMT_FLAG_LENGTH_PREFIXED ((emt_size_t) 2)

/// Use python's str.format function for formatting.
#define EMT_PY_FORMAT ((emt_size_t) 0)
/// Do not use any formatter; print the string as-is. All additional arguments are discarded.
#define EMT_RAW_FORMAT ((emt_size_t) 1)
/// Use python's C-style formatter
#define EMT_C_STYLE_FORMAT ((emt_size_t) 2)
/// Do not use any formatter; print the string as-is. All additional arguments are discarded.
#define EMT_NO_FORMAT ((emt_size_t) 3)

/// Send raw bytestream without any formatting.
#define EMT_ENCODING_NONE ((emt_size_t) 0)
/// Use COBS encoding for the bytestream.
#define EMT_ENCODING_COBS ((emt_size_t) 1)
#define EMT_ENCODING_COBS_PASSTHROUGH ((emt_size_t) 2)
#endif // (C23/C++11) enum vs macros

#ifdef __cplusplus
}
#endif
