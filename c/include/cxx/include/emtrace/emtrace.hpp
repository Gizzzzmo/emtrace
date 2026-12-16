// DO NOT MODIFY DIRECTLY! Header is auto-generated from c/header-generator/cxx/emtrace_header.hpp
// and c/header-generator/c/emtrace_common.h using this python script:
// c/header-generator/build_macro.py
#ifndef EMTRACE_EMTRACE_HPP
#define EMTRACE_EMTRACE_HPP
#ifdef EMTRACE_COMMON
#if (defined(EMTRACE_VERSION_MAJOR) && EMTRACE_VERSION_MAJOR != 0) ||                              \
    (defined(EMTRACE_VERSION_MINOR) && EMTRACE_VERSION_MINOR != 6) ||                              \
    (defined(EMTRACE_VERSION_PATCH) && EMTRACE_VERSION_PATCH != 1)
#error                                                                                             \
    "version mismatch between this header and another previously included one (probably C++ variant emtrace.hpp)"
#endif
#else // EMTRACE_COMMON
#define EMTRACE_COMMON
#define EMTRACE_VERSION_MAJOR 0
#define EMTRACE_VERSION_MINOR 6
#define EMTRACE_VERSION_PATCH 1

// NOLINTBEGIN(modernize-*,bugprone-casting-through-void)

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
// NOLINTEND(modernize-*,bugprone-casting-through-void)

#endif // EMTRACE_COMMON

#include <array>
#include <concepts>
#include <cstddef>
#include <cstring>
#include <exception>
#include <ios>
#include <iostream>
#include <mutex>
#include <optional>
#include <ranges>
#include <span>
#include <string>
#include <string_view>
#include <tuple>
#include <type_traits>
#include <utility>
#include <variant>
#include <vector>

#ifdef EMT_SINGLE_THREADED
#define EMT_THREAD_LOCAL
#else
#define EMT_THREAD_LOCAL thread_local
#endif

// NOLINTBEGIN(readability-named-parameter)
namespace emt {

template <typename Error>
struct TraceException : std::exception {
    Error e;
    // The forwarding constructor must not capture TraceException itself: with some standard
    // libraries (e.g. MSVC's) the implicit move constructor is deleted, and the unconstrained
    // template would then win over the copy constructor when throwing.
    template <typename... Args>
        requires((!std::same_as<std::remove_cvref_t<Args>, TraceException> && ...))
    explicit TraceException(Args&&... args) : e{std::forward<Args>(args)...} {}

    TraceException(const TraceException&) = default;
    TraceException(TraceException&&) = default;
    auto operator=(const TraceException&) -> TraceException& = default;
    auto operator=(TraceException&&) -> TraceException& = default;
    ~TraceException() override = default;

    [[nodiscard]] auto what() const noexcept -> const char* override {
        if constexpr (requires(Error e) {
                          { e.what() } -> std::same_as<const char*>;
                      }) {
            return e.what();
        } else {
            return "Error while emitting Trace";
        }
    }
};

template <typename... T>
struct Ts {};

template <emt_size_t N>
    requires(N >= 1)
struct StringLiteral {
    constexpr StringLiteral(const char (&str)[N]) {
        for (emt_size_t i = 0; i < N; i++) {
            value[i] = str[i];
        }
    }

    constexpr StringLiteral() : value{} {}

    template <emt_size_t M>
    constexpr auto operator+(const StringLiteral<M>& other) -> StringLiteral<N + M - 1> {
        StringLiteral<N + M - 1> concat{};
        for (emt_size_t i = 0; i < N - 1; i++) {
            concat.value[i] = value[i];
        }

        for (emt_size_t i = 0; i < M; i++) {
            concat.value[i + N - 1] = other.value[i];
        }

        return concat;
    }

    char value[N];
};

template <emt_size_t N>
StringLiteral(const char (&str)[N]) -> StringLiteral<N>;

/// A child of a composite type: e.g. the element type of a list, or a field of a struct (whose name
/// is `l`). `padding_` is the number of bytes that follow each value of the child in the runtime
/// stream, and are ignored when decoding it: e.g. the gap between a field and the next one (or the
/// end of the struct) when the memory of a struct is emitted as a whole.
template <typename T, StringLiteral l = "", emt_size_t padding_ = 0>
struct Child {
    using Type = T;
    static constexpr StringLiteral lit = l;
    static constexpr emt_size_t padding = padding_;
};

template <typename T, StringLiteral name_>
struct Member {
    using Type = T;
    static constexpr StringLiteral name = name_;
    emt_size_t offset;
};

template <typename T>
struct Sink {};

template <typename T>
struct Trace {};

namespace internal {

template <typename T>
struct IsChildImpl {
    static constexpr bool value = false;
};

template <typename T, StringLiteral l, emt_size_t padding>
struct IsChildImpl<Child<T, l, padding>> {
    static constexpr bool value = true;
};

template <typename T>
concept IsChild = IsChildImpl<T>::value;

template <typename... Args>
struct ConcatImpl {
    using Type = Ts<>;
};

template <typename... Args1, typename... Args2>
struct ConcatImpl<Ts<Args1...>, Ts<Args2...>> {
    using Type = Ts<Args1..., Args2...>;
};

template <typename T, typename... Args>
struct ConcatImpl<T, Args...> {
    using Type = ConcatImpl<T, typename ConcatImpl<Args...>::Type>::Type;
};

template <typename... Args>
using Concat = ConcatImpl<Args...>::Type;

static_assert(std::same_as<Concat<Ts<>, Ts<>>, Ts<>>);
static_assert(std::same_as<Concat<Ts<int>>, Ts<int>>);
static_assert(std::same_as<Concat<Ts<int>, Ts<>>, Ts<int>>);
static_assert(std::same_as<Concat<Ts<int>, Ts<int>>, Ts<int, int>>);
static_assert(std::same_as<Concat<Ts<int>, Ts<int>, Ts<int>>, Ts<int, int, int>>);

template <typename... Ts, typename F>
constexpr void for_types(F&& f) {
    (f.template operator()<Ts>(), ...);
}

template <auto... Vs, typename F>
constexpr void for_vals(F&& f) {
    (f.template operator()<Vs>(), ...);
}

template <typename T>
struct ForTsImpl {};

template <template <typename...> typename C, typename... Args>
struct ForTsImpl<C<Args...>> {
    template <typename F>
    static constexpr void fn(F&& f) {
        for_types<Args...>(std::forward<F>(f));
    }
};

template <typename T, typename F>
constexpr void for_ts(F&& f) {
    ForTsImpl<T>::fn(std::forward<F>(f));
}

template <typename T>
struct GetTraceImpl {
    using Type = Trace<T>;
};

template <IsChild T>
struct GetTraceImpl<T> {
    using Type = Trace<typename T::Type>;
};

template <typename T>
using GetTrace = GetTraceImpl<T>::Type;
} // namespace internal

static constexpr emt_size_t py_fmt = EMT_PY_FORMAT;
static constexpr emt_size_t raw_fmt = EMT_RAW_FORMAT;
static constexpr emt_size_t c_style_fmt = EMT_C_STYLE_FORMAT;
static constexpr emt_size_t no_fmt = EMT_NO_FORMAT;

enum class Infallible {};

struct NullTerminated {
    unsigned char terminator_length;
};
struct LengthPrefixed {};
struct StaticSize {
    emt_size_t size;
};

using SizeType = std::variant<NullTerminated, LengthPrefixed, StaticSize>;

/// Error type of a sink, accepting either a sink type or a reference to one
template <typename S>
using SinkError = Sink<S>::Error;

template <typename T>
concept IsSink = requires(T t, Sink<T> sink_impl, const void* ptr, emt_size_t size) {
    typename Sink<T>::Error;
    { Sink<T>{std::forward<T>(t), ptr, size} } -> std::same_as<Sink<T>>;
    { sink_impl.begin() } -> std::same_as<std::optional<SinkError<T>>>;
    { Sink<T>::out_ptr(sink_impl, ptr) } -> std::same_as<std::optional<SinkError<T>>>;
    { sink_impl.out(ptr, size) } -> std::same_as<std::optional<SinkError<T>>>;
    { std::move(sink_impl).finish() } -> std::same_as<std::optional<SinkError<T>>>;
    std::integral_constant<unsigned char, Sink<T>::ptr_encoding_id>{};
};

namespace internal {

template <typename SinkImpl>
constexpr auto sink_impl_has_packet_header() -> bool {
    if constexpr (requires { std::integral_constant<bool, SinkImpl::has_packet_header>{}; }) {
        return SinkImpl::has_packet_header;
    } else {
        return false;
    }
}

template <typename S>
constexpr auto sink_has_packet_header() -> bool {
    return sink_impl_has_packet_header<Sink<S>>();
}

/// Stand-in for the PHDR record when the configured sink has no packet header. It deliberately
/// looks nothing like a record so that it is ignored by the parser.
struct NoPhdrRecord {
    unsigned char padding = 0;
};

/// Creates the PHDR record for a global sink, or the placeholder above.
///
/// The record has to be defined at namespace scope: MSVC silently drops function-local statics that
/// are placed in a custom section with `__declspec(allocate)`.
template <
    typename SinkImpl,
    StringLiteral file,
    emt_size_t line,
    bool = sink_impl_has_packet_header<SinkImpl>()>
struct PhdrRecord {
    static constexpr auto make() -> decltype(SinkImpl::template make_header_record<file>(line)) {
        return SinkImpl::template make_header_record<file>(line);
    }
};

template <typename SinkImpl, StringLiteral file, emt_size_t line>
struct PhdrRecord<SinkImpl, file, line, false> {
    static constexpr auto make() -> NoPhdrRecord { return {}; }
};

template <typename SI>
auto out_pointer_absolute(
    SI&& sink_impl, const void* record, emt_size_t ptr_width, unsigned char alignment_power
) -> std::optional<typename std::remove_reference_t<SI>::Error> {
    const emt_ptr_t shifted = reinterpret_cast<emt_ptr_t>(record) >> alignment_power;

    std::array<unsigned char, sizeof(emt_ptr_t)> bytes{};
    for (emt_size_t i = 0; i < ptr_width; i++) {
        bytes[i] = static_cast<unsigned char>(shifted >> (i * 8));
    }

    return std::forward<SI>(sink_impl).out(bytes.data(), ptr_width);
}

template <typename SI>
auto out_pointer_mgic_delta(
    SI&& sink_impl, const void* record, const void* mgic, unsigned char alignment_power
) -> std::optional<typename std::remove_reference_t<SI>::Error> {
    const emt_ptr_t target = reinterpret_cast<emt_ptr_t>(record) >> alignment_power;
    const emt_ptr_t base = reinterpret_cast<emt_ptr_t>(mgic) >> alignment_power;
    emt_ptr_t value = target >= base ? (target - base) << 1 : (((base - target) << 1) - 1);

    std::array<unsigned char, sizeof(emt_ptr_t) * 2> bytes{};
    emt_size_t length = 0;
    do {
        auto byte = static_cast<unsigned char>(value & 0x7F);
        value >>= 7;
        if (value != 0) {
            byte |= 0x80;
        }
        bytes[length++] = byte;
    } while (value != 0);

    return std::forward<SI>(sink_impl).out(bytes.data(), length);
}

template <unsigned char PTR_ENCODING, typename SI>
auto out_pointer(
    SI&& sink_impl,
    const void* record,
    const void* mgic,
    emt_size_t ptr_width,
    unsigned char alignment_power
) -> std::optional<typename std::remove_reference_t<SI>::Error> {
    if constexpr (PTR_ENCODING == EMT_PTR_ENCODING_MGIC_DELTA) {
        return out_pointer_mgic_delta(std::forward<SI>(sink_impl), record, mgic, alignment_power);
    } else if constexpr (PTR_ENCODING == EMT_PTR_ENCODING_ABSOLUTE) {
        return out_pointer_absolute(
            std::forward<SI>(sink_impl), record, ptr_width, alignment_power
        );
    } else {
        return std::nullopt;
    }
}

/// Guards whole-record writes to a stream. Shared by every stream sink, so that records emitted
/// from different threads never interleave, even when they target different streams.
inline auto stream_mutex() -> std::mutex& {
    static std::mutex mutex;
    return mutex;
}

} // namespace internal

struct StdoutSink {};

template <>
struct Sink<StdoutSink&> {
    using Error = Infallible;
    static constexpr unsigned char encoding_id = EMT_ENCODING_NONE;
    static constexpr emt_size_t ptr_width = EMT_DEFAULT_PTR_WIDTH;
    static constexpr unsigned char alignment_power = EMT_DEFAULT_ALIGNMENT_POWER;
    static constexpr unsigned char ptr_encoding_id = EMT_DEFAULT_PTR_ENCODING;

    Sink(StdoutSink, const void*, emt_size_t) : stream(std::cout) {}

    static auto begin() -> std::optional<Error> { return std::nullopt; }

    template <typename S>
    static auto out_ptr(S&& sink_impl, const void* record)
        -> std::optional<typename std::remove_reference_t<S>::Error> {
        return internal::out_pointer<ptr_encoding_id>(
            std::forward<S>(sink_impl), record, &::g_emt_default_magic, ptr_width, alignment_power
        );
    }

    auto out(const void* ptr, emt_size_t size) -> std::optional<Error> {
        if (size != 0) {
            buffer.append(static_cast<const char*>(ptr), static_cast<std::size_t>(size));
        }
        return std::nullopt;
    }

    /// Writes the whole record at once, so records from different threads never interleave. A
    /// record that is abandoned before `finish` (e.g. because a wrapping sink failed) is dropped.
    auto finish() -> std::optional<Error> {
        const std::lock_guard<std::mutex> lock{internal::stream_mutex()};
        if (!buffer.empty()) {
            stream.write(buffer.data(), static_cast<std::streamsize>(buffer.size()));
            buffer.clear();
        }
        return std::nullopt;
    }

private:
    std::ostream& stream;
    std::string buffer;
};

static_assert(IsSink<StdoutSink&>);

template <>
struct Sink<std::ostream&> {
    using Error = Infallible;
    static constexpr unsigned char encoding_id = EMT_ENCODING_NONE;
    static constexpr emt_size_t ptr_width = EMT_DEFAULT_PTR_WIDTH;
    static constexpr unsigned char alignment_power = EMT_DEFAULT_ALIGNMENT_POWER;
    static constexpr unsigned char ptr_encoding_id = EMT_DEFAULT_PTR_ENCODING;

    Sink(std::ostream& s, const void*, emt_size_t) : stream(s) {}

    static auto begin() -> std::optional<Error> { return std::nullopt; }

    template <typename SI>
    [[nodiscard]]
    static auto out_ptr(SI&& sink_impl, const void* record)
        -> std::optional<typename std::remove_reference_t<SI>::Error> {
        return internal::out_pointer<ptr_encoding_id>(
            std::forward<SI>(sink_impl), record, &::g_emt_default_magic, ptr_width, alignment_power
        );
    }

    auto out(const void* ptr, emt_size_t size) -> std::optional<Error> {
        if (size != 0) {
            buffer.append(static_cast<const char*>(ptr), static_cast<std::size_t>(size));
        }
        return std::nullopt;
    }

    /// Writes the whole record at once, so records from different threads never interleave. A
    /// record that is abandoned before `finish` (e.g. because a wrapping sink failed) is dropped.
    auto finish() -> std::optional<Error> {
        const std::lock_guard<std::mutex> lock{internal::stream_mutex()};
        if (!buffer.empty()) {
            stream.write(buffer.data(), static_cast<std::streamsize>(buffer.size()));
            buffer.clear();
        }
        return std::nullopt;
    }

private:
    std::ostream& stream;
    std::string buffer;
};

struct DefaultSink {};

template <>
struct Sink<DefaultSink> {
    const void* record;
    emt_size_t total_size;

    using Error = Infallible;
    static constexpr unsigned char ptr_encoding_id = EMT_DEFAULT_PTR_ENCODING;

    Sink(const DefaultSink, const void* record, emt_size_t total_size)
        : record(record), total_size(total_size) {}

    [[nodiscard]] auto begin() const -> std::optional<Error> {
        emt_default_begin(record, total_size, nullptr);
        return std::nullopt;
    }

    template <typename S>
    [[nodiscard]] static auto out_ptr(S&& sink_impl, const void* record)
        -> std::optional<typename std::remove_reference_t<S>::Error> {
        emt_default_serialize_pointer(
            record,
            [](const void* data, emt_size_t size, void* extra_arg) -> void {
                (void) std::forward<S>(*reinterpret_cast<std::remove_reference_t<S>*>(extra_arg))
                    .out(data, size);
            },
            &sink_impl
        );
        return std::nullopt;
    }

    [[nodiscard]]
    static auto out(const void* data, emt_size_t size) -> std::optional<Error> {
        emt_default_out(data, size, nullptr);
        return std::nullopt;
    }

    [[nodiscard]] auto finish() const -> std::optional<Error> {
        emt_default_finish(record, total_size, nullptr);
        return std::nullopt;
    }
};

/// Shifts the record address right by `SHIFT` bits and serializes it according
/// to `PTR_ENCODING`: either `N_BYTES` least-significant bytes (absolute,
/// little-endian), or an MGIC-relative zigzag LEB128 varint (delta).
template <
    emt_size_t N_BYTES,
    unsigned char SHIFT,
    typename S = StdoutSink,
    unsigned char PTR_ENCODING = EMT_DEFAULT_PTR_ENCODING>
    requires(
        (IsSink<S> || IsSink<S&>) && N_BYTES > 0 && N_BYTES <= sizeof(emt_ptr_t) &&
        SHIFT < sizeof(emt_ptr_t) * 8
    )
struct ChangePtr {
    S inner;
};

template <emt_size_t N_BYTES, unsigned char SHIFT, typename S, unsigned char PTR_ENCODING>
    requires(
        IsSink<S&> && N_BYTES > 0 && N_BYTES <= sizeof(emt_ptr_t) && SHIFT < sizeof(emt_ptr_t) * 8
    )
struct Sink<ChangePtr<N_BYTES, SHIFT, S, PTR_ENCODING>&> : Sink<S&> {
    static constexpr emt_size_t ptr_width = N_BYTES;
    static constexpr unsigned char alignment_power = SHIFT;
    static constexpr unsigned char ptr_encoding_id = PTR_ENCODING;
    using Error = Sink<S&>::Error;

    Sink(
        ChangePtr<ptr_width, alignment_power, S, ptr_encoding_id>& s,
        const void* record,
        emt_size_t total_size
    )
        : Sink<S&>{s.inner, record, total_size} {}

    template <typename SI>
    static auto out_ptr(SI&& sink_impl, const void* record)
        -> std::optional<typename std::remove_reference_t<SI>::Error> {
        return internal::out_pointer<ptr_encoding_id>(
            std::forward<SI>(sink_impl), record, &::g_emt_default_magic, ptr_width, alignment_power
        );
    }
};

template <typename S, emt_size_t N_BYTES, unsigned char SHIFT, unsigned char PTR_ENCODING>
    requires(
        IsSink<S> && N_BYTES > 0 && N_BYTES <= sizeof(emt_ptr_t) && SHIFT < sizeof(emt_ptr_t) * 8
    )
struct Sink<ChangePtr<N_BYTES, SHIFT, S, PTR_ENCODING>> : Sink<S> {
    static constexpr emt_size_t ptr_width = N_BYTES;
    static constexpr unsigned char alignment_power = SHIFT;
    static constexpr unsigned char ptr_encoding_id = PTR_ENCODING;
    using Error = Sink<S>::Error;

    Sink(
        ChangePtr<ptr_width, alignment_power, S, ptr_encoding_id>&& s,
        const void* record,
        emt_size_t total_size
    )
        : Sink<S>{std::move(s.inner), record, total_size} {}

    template <typename SI>
    static auto out_ptr(SI&& sink_impl, const void* record)
        -> std::optional<typename std::remove_reference_t<SI>::Error> {
        return internal::out_pointer<ptr_encoding_id>(
            std::forward<SI>(sink_impl), record, &::g_emt_default_magic, ptr_width, alignment_power
        );
    }
};

static_assert(IsSink<ChangePtr<1, 1, DefaultSink>>);

struct CobsEncoder {
    template <typename S>
    auto encode(S& sink_impl, const void* data, emt_size_t size)
        -> std::optional<typename S::Error> {
        const auto* bytes = reinterpret_cast<const unsigned char*>(data);

        for (emt_size_t i = 0; i < size; i++) {
            unsigned char byte = bytes[i];
            // A full block is written with the code 0xff, which means that it is not followed
            // by an (implicit) zero. So it has to be written before looking at the next byte, even
            // if that is a zero.
            if (pos == 254) {
                unsigned char ptr = 0xff;
                if (auto err = sink_impl.out(&ptr, 1)) {
                    return err;
                }
                if (auto err = sink_impl.out(buffer.data(), 254)) {
                    return err;
                }
                pos = 0;
            }
            if (byte == 0) {
                unsigned char ptr = pos + 1;
                if (auto err = sink_impl.out(&ptr, 1)) {
                    return err;
                }

                if (auto err = sink_impl.out(buffer.data(), pos)) {
                    return err;
                }
                pos = 0;
                continue;
            }
            buffer[pos] = byte;
            pos++;
        }

        return std::nullopt;
    }

    template <typename S>
    auto finalize(S& sink_impl) -> std::optional<typename S::Error> {
        if (pos > 0) {
            unsigned char ptr = pos + 1;
            if (auto err = sink_impl.out(&ptr, 1)) {
                return err;
            }
            if (auto err = sink_impl.out(buffer.data(), pos)) {
                return err;
            }
        } else {
            unsigned char ptr = 1;
            if (auto err = sink_impl.out(&ptr, 1)) {
                return err;
            }
        }
        unsigned char zero = 0;
        if (auto err = sink_impl.out(&zero, 1)) {
            return err;
        }
        pos = 0;
        return std::nullopt;
    }

private:
    std::array<unsigned char, 254> buffer;
    unsigned char pos{0};
};

template <typename S = StdoutSink>
    requires(
        (IsSink<S> && Sink<S>::encoding_id == EMT_ENCODING_NONE &&
         !internal::sink_has_packet_header<S>()) ||
        (IsSink<S&> && Sink<S&>::encoding_id == EMT_ENCODING_NONE &&
         !internal::sink_has_packet_header<S&>())
    )
struct Cobs {
    S inner;
};

Cobs() -> Cobs<StdoutSink>;

template <typename S>
    requires(
        IsSink<S> && Sink<S>::encoding_id == EMT_ENCODING_NONE &&
        !internal::sink_has_packet_header<S>()
    )
struct Sink<Cobs<S>> {
    using Error = Sink<S>::Error;
    static constexpr unsigned char encoding_id = EMT_ENCODING_COBS;
    static constexpr emt_size_t ptr_width = Sink<S>::ptr_width;
    static constexpr unsigned char alignment_power = Sink<S>::alignment_power;
    static constexpr unsigned char ptr_encoding_id = Sink<S>::ptr_encoding_id;

    Sink(Cobs<S>&& sink, const void* record, emt_size_t total_size)
        : inner{std::move(sink.inner), record, total_size} {}

    [[nodiscard]] auto begin() const -> std::optional<Error> { return inner.begin(); }

    template <typename SI>
    [[nodiscard]] static auto out_ptr(SI&& sink_impl, const void* record)
        -> std::optional<typename std::remove_reference_t<SI>::Error> {
        return Sink<S>::out_ptr(std::forward<SI>(sink_impl), record);
    }

    [[nodiscard]]
    auto out(const void* data, emt_size_t size) -> std::optional<Error> {
        return encoder.encode(inner, data, size);
    }

    [[nodiscard]] auto finish() const -> std::optional<Error> {
        if (auto err = encoder.finalize(inner)) {
            return err;
        }

        return std::move(inner).finish();
    }

private:
    Sink<S> inner;
    CobsEncoder encoder{};
};

template <typename S>
    requires(
        IsSink<S&> && Sink<S&>::encoding_id == EMT_ENCODING_NONE &&
        !internal::sink_has_packet_header<S&>()
    )
struct Sink<Cobs<S>&> {
    using Error = Sink<S&>::Error;
    static constexpr unsigned char encoding_id = EMT_ENCODING_COBS;
    static constexpr emt_size_t ptr_width = Sink<S&>::ptr_width;
    static constexpr unsigned char alignment_power = Sink<S&>::alignment_power;
    static constexpr unsigned char ptr_encoding_id = Sink<S&>::ptr_encoding_id;

    Sink(Cobs<S>& sink, const void* record, emt_size_t total_size)
        : inner{sink.inner, record, total_size} {}

    [[nodiscard]] auto begin() -> std::optional<Error> { return inner.begin(); }

    template <typename SI>
    [[nodiscard]] static auto out_ptr(SI&& sink_impl, const void* record)
        -> std::optional<typename std::remove_reference_t<SI>::Error> {
        return Sink<S&>::out_ptr(std::forward<SI>(sink_impl), record);
    }

    [[nodiscard]]
    auto out(const void* data, emt_size_t size) -> std::optional<Error> {
        return encoder.encode(inner, data, size);
    }

    [[nodiscard]] auto finish() && -> std::optional<Error> {
        if (auto err = encoder.finalize(inner)) {
            return err;
        }

        return std::move(inner).finish();
    }

private:
    Sink<S&> inner;
    CobsEncoder encoder{};
};

namespace internal {

template <bool thrw = true>
struct OptThrow {
    static constexpr bool value = thrw;
};

template <emt_size_t formatter>
struct OptFormatter {
    static constexpr emt_size_t value = formatter;
};

template <emt_size_t alignment>
    requires((alignment & (alignment - 1)) == 0)
struct OptAlignment {
    static constexpr emt_size_t value = alignment;
};

template <typename S>
struct OptSink {
    S sink;
};

template <typename T>
struct IsOptThrowImpl {
    static constexpr bool value = false;
};

template <typename T>
struct IsOptFormatterImpl {
    static constexpr bool value = false;
};

template <typename T>
struct IsOptAlignmentImpl {
    static constexpr bool value = false;
};

template <typename T>
struct IsOptSinkImpl {
    static constexpr bool value = false;
};

template <bool thrw>
struct IsOptThrowImpl<OptThrow<thrw>> {
    static constexpr bool value = true;
};

template <emt_size_t formatter>
struct IsOptFormatterImpl<OptFormatter<formatter>> {
    static constexpr bool value = true;
};

template <emt_size_t alignment>
struct IsOptAlignmentImpl<OptAlignment<alignment>> {
    static constexpr bool value = true;
};

template <typename T>
struct IsOptSinkImpl<OptSink<T>> {
    static constexpr bool value = true;
};

template <typename T>
concept IsOptThrow = IsOptThrowImpl<T>::value;

template <typename T>
concept IsOptFormatter = IsOptFormatterImpl<T>::value;

template <typename T>
concept IsOptAlignment = IsOptAlignmentImpl<T>::value;

template <typename T>
concept IsOptSink = IsOptSinkImpl<T>::value;

template <typename T>
concept IsOpt = IsOptThrow<T> || IsOptFormatter<T> || IsOptAlignment<T> || IsOptSink<T>;

template <typename T>
struct IsStringLitImpl {
    static constexpr bool value = false;
};

template <emt_size_t n>
struct IsStringLitImpl<StringLiteral<n>> {
    static constexpr bool value = true;
};

template <typename T>
concept IsStringLit = IsStringLitImpl<T>::value;

template <typename T>
struct IsTsOfChildrenImpl {
    static constexpr bool value = false;
};

template <typename... Args>
struct IsTsOfChildrenImpl<Ts<Args...>> {
    static constexpr bool value = (true && ... && IsChild<Args>);
};

template <typename T>
concept IsTsOfChildren = IsTsOfChildrenImpl<T>::value;

template <typename T>
consteval auto constexpr_check(T t) -> T {
    return t;
}

} // namespace internal

template <typename T>
concept Traceable =
    internal::IsTsOfChildren<typename Trace<T>::Children> && requires(T t, Sink<DefaultSink> s) {
        { Trace<T>::size(t) } -> std::same_as<emt_size_t>;
        { Trace<T>::serialize(t, s) } -> std::same_as<std::optional<SinkError<DefaultSink>>>;

        { internal::constexpr_check(Trace<T>::type_id) } -> internal::IsStringLit;
        { internal::constexpr_check(Trace<T>::size_type) } -> std::same_as<SizeType>;
        { internal::constexpr_check(Trace<T>::simple) } -> std::same_as<bool>;
    };

namespace internal {

template <typename... Args>
constexpr auto get_num_non_opt_args() -> emt_size_t {
    return (emt_size_t{0} + ... + (IsOpt<Args> ? 0 : 1));
}

static_assert(get_num_non_opt_args<>() == 0);
static_assert(get_num_non_opt_args<int>() == 1);
static_assert(get_num_non_opt_args<int, char, long>() == 3);
static_assert(get_num_non_opt_args<int, OptThrow<true>, OptSink<int&>>() == 1);
static_assert(get_num_non_opt_args<OptFormatter<EMT_PY_FORMAT>>() == 0);
static_assert(get_num_non_opt_args<int, OptThrow<true>, int>() == 2);

template <typename... Args>
constexpr auto get_throw() -> bool {
    bool value = false;
    for_types<Args...>([&]<typename T>() -> void {
        if constexpr (IsOptThrow<T>) {
            value = T::value;
        }
    });
    return value;
}

static_assert(!get_throw<>());
static_assert(!get_throw<int, int, int>());
static_assert(!get_throw<OptThrow<false>>());
static_assert(get_throw<OptThrow<true>>());
static_assert(get_throw<OptThrow<false>, OptThrow<true>>());
static_assert(get_throw<int, int, OptThrow<false>, int, OptThrow<true>, int>());

template <typename... Args>
constexpr auto get_formatter() -> emt_size_t {
    emt_size_t value = get_num_non_opt_args<Args...>() == 0 ? EMT_RAW_FORMAT : EMT_PY_FORMAT;

    for_types<Args...>([&]<typename T>() -> void {
        if constexpr (IsOptFormatter<T>) {
            value = T::value;
        }
    });
    return value;
}

static_assert(EMT_RAW_FORMAT == get_formatter<>());
static_assert(EMT_RAW_FORMAT == get_formatter<OptThrow<true>>());
static_assert(EMT_RAW_FORMAT == get_formatter<OptSink<int&>>());
static_assert(EMT_PY_FORMAT == get_formatter<int>());
static_assert(EMT_PY_FORMAT == get_formatter<int, int, int>());
static_assert(EMT_PY_FORMAT == get_formatter<OptFormatter<EMT_PY_FORMAT>>());
static_assert(EMT_C_STYLE_FORMAT == get_formatter<OptFormatter<EMT_C_STYLE_FORMAT>>());
static_assert(
    EMT_C_STYLE_FORMAT ==
    get_formatter<OptFormatter<EMT_PY_FORMAT>, OptFormatter<EMT_C_STYLE_FORMAT>>()
);
static_assert(
    EMT_C_STYLE_FORMAT == get_formatter<
                              int,
                              int,
                              OptFormatter<EMT_PY_FORMAT>,
                              int,
                              OptFormatter<EMT_C_STYLE_FORMAT>,
                              int>()
);

template <typename... Args>
constexpr auto get_alignment() -> emt_size_t {
    emt_size_t value = EMT_DEFAULT_ALIGNMENT;

    for_types<Args...>([&]<typename T>() -> void {
        if constexpr (IsOptAlignment<T>) {
            value = T::value;
        }
    });
    return value;
}

constexpr auto get_sink() -> DefaultSink { return DefaultSink{}; }

template <typename T>
constexpr auto get_sink(const T&) -> DefaultSink {
    return DefaultSink{};
}

template <typename T>
    requires(IsOptSink<T>)
constexpr auto get_sink(const T& t) -> decltype(auto) {
    if constexpr (std::is_rvalue_reference_v<decltype(t.sink)>) {
        return std::move(t.sink);
    } else {
        return t.sink;
    }
}

template <typename T, typename U, typename... Args>
    requires(IsOptSink<U>)
constexpr auto get_sink(const T&, const U& u, const Args&... args) -> decltype(auto) {
    return get_sink(u, args...);
}

template <typename T, typename U, typename... Args>
    requires(!IsOptSink<U>)
constexpr auto get_sink(const T& t, const U&, const Args&... args) -> decltype(auto) {
    return get_sink(t, args...);
}

template <typename... Args>
struct AllTypesImpl {
    using Type = Ts<>;
};

template <>
struct AllTypesImpl<Ts<>> {
    using Type = Ts<>;
};

template <typename T, typename... Args>
    requires(IsOpt<T>)
struct AllTypesImpl<T, Args...> {
    using Type = Concat<typename AllTypesImpl<Args...>::Type>;
};

template <typename T, typename... Args>
struct AllTypesImpl<T, Args...> {
    using Type = Concat<
        Ts<T>,
        typename AllTypesImpl<typename Trace<T>::Children>::Type,
        typename AllTypesImpl<Args...>::Type>;
};

// The children of a type, each followed by its own descendants (i.e. in pre-order).
template <IsChild C, typename... Cs>
struct AllTypesImpl<Ts<C, Cs...>> {
    using Type = Concat<
        Ts<C>,
        typename AllTypesImpl<typename Trace<typename C::Type>::Children>::Type,
        typename AllTypesImpl<Ts<Cs...>>::Type>;
};

template <typename... Ts>
using AllTypes = AllTypesImpl<Ts...>::Type;

template <emt_size_t total_size, Member... Ms>
    requires(Traceable<typename decltype(Ms)::Type> && ...)
struct StructChildrenImpl {
    using Type = Ts<>;
};

template <emt_size_t total_size, Member M>
struct StructChildrenImpl<total_size, M> {
    using Type = Ts<Child<
        typename decltype(M)::Type,
        M.name,
        total_size - M.offset - sizeof(typename decltype(M)::Type)>>;
};

template <emt_size_t total_size, Member M1, Member M2, Member... Ms>
struct StructChildrenImpl<total_size, M1, M2, Ms...> {
    using Type = Concat<
        Ts<Child<
            typename decltype(M1)::Type,
            M1.name,
            M2.offset - M1.offset - sizeof(typename decltype(M1)::Type)>>,
        typename StructChildrenImpl<total_size, M2, Ms...>::Type>;
};

template <emt_size_t total_size, Member... Ms>
using StructChildren = StructChildrenImpl<total_size, Ms...>::Type;

template <typename T, Member M1, Member... Ms>
constexpr auto members_consistent() -> bool {
    if (M1.offset != 0) {
        return false;
    }

    emt_size_t last_offset = 0;
    bool consistent = true;

    for_vals<M1, Ms...>([&]<Member M>() -> void {
        if (last_offset > M.offset) {
            consistent = false;
        }
        if (M.offset + sizeof(typename decltype(M)::Type) > sizeof(T)) {
            consistent = false;
        }
        last_offset = M.offset;
    });
    return consistent;
}

} // namespace internal

template <
    StringLiteral type_id_,
    typename T,
    typename Children_ = Ts<>,
    emt_size_t size_ = std::same_as<Children_, Ts<>> ? sizeof(T) : 1>
    requires(internal::IsTsOfChildren<Children_>)
struct SimpleTrace {
    using Children = Children_;
    static constexpr StringLiteral type_id = type_id_;
    static constexpr SizeType size_type = StaticSize{size_};
    static constexpr bool simple = true;
    template <typename S>
    static auto serialize(const T& val, S& sink) -> std::optional<typename S::Error> {
        return sink.out(&val, sizeof(T));
    }
    static auto size(const T&) -> emt_size_t { return sizeof(T); }
};

template <typename T>
    requires(std::unsigned_integral<T>)
struct Trace<T> : SimpleTrace<"unsigned", T> {};

static_assert(Traceable<unsigned int>);

template <typename T>
    requires(std::signed_integral<T>)
struct Trace<T> : SimpleTrace<"signed", T> {};

static_assert(Traceable<int>);

template <>
struct Trace<bool> : SimpleTrace<"bool", bool> {};

template <>
struct Trace<char> : SimpleTrace<"char", char> {};

template <>
struct Trace<unsigned char> : SimpleTrace<"char", unsigned char> {};

template <>
struct Trace<signed char> : SimpleTrace<"signed char", signed char> {};

template <typename T>
    requires(std::floating_point<T>)
struct Trace<T> : SimpleTrace<"float", T> {};

static_assert(Traceable<float>);
static_assert(Traceable<double>);

static_assert(std::same_as<
              internal::StructChildren<sizeof(int), Member<int, "a">{.offset = 0}>,
              Ts<Child<int, "a", 0>>>);

static_assert(std::same_as<
              internal::StructChildren<sizeof(int) + 1, Member<int, "a">{.offset = 0}>,
              Ts<Child<int, "a", 1>>>);

template <typename T, Member... Ms>
    requires(internal::members_consistent<T, Ms...>())
struct SimpleStruct {
    using Children = internal::StructChildren<sizeof(T), Ms...>;
    static constexpr StringLiteral type_id = "struct";
    static constexpr SizeType size_type = StaticSize{1};
    static constexpr bool simple = true;
    template <typename S>
    static auto serialize(const T& val, S& sink) -> std::optional<typename S::Error> {
        return sink.out(&val, sizeof(T));
    }
    static auto size(const T&) -> emt_size_t { return sizeof(T); }
};

#define EMT_MEMBER(struct, name)                                                                   \
    ::emt::Member<decltype(std::declval<struct>().name), #name> { offsetof(struct, name) }

template <>
struct Trace<std::string> {
    using Children = Ts<>;
    static constexpr StringLiteral type_id = "string";
    static constexpr SizeType size_type = NullTerminated{1};
    static constexpr bool simple = false;
    template <typename S>
    static auto serialize(const std::string& str, S& sink_impl)
        -> std::optional<typename S::Error> {
        return sink_impl.out(str.data(), str.size());
    }
    static auto size(const std::string& str) -> emt_size_t { return str.size(); }
};

static_assert(Traceable<std::string>);

template <>
struct Trace<std::string_view> {
    using Children = Ts<>;
    static constexpr StringLiteral type_id = "string";
    static constexpr SizeType size_type = NullTerminated{1};
    static constexpr bool simple = false;
    template <typename S>
    static auto serialize(std::string_view sv, S& sink_impl) -> std::optional<typename S::Error> {
        return sink_impl.out(sv.data(), sv.size());
    }
    static auto size(std::string_view sv) -> emt_size_t { return sv.size(); }
};

template <>
struct Trace<const char*> {
    using Children = Ts<>;
    static constexpr StringLiteral type_id = "string";
    static constexpr SizeType size_type = NullTerminated{1};
    static constexpr bool simple = false;
    template <typename S>
    static auto serialize(const char* str, S& sink) -> std::optional<typename S::Error> {
        return sink.out(str, std::strlen(str));
    }
    static auto size(const char* str) -> emt_size_t { return std::strlen(str); }
};

static_assert(Traceable<const char*>);

namespace internal {

template <typename S>
auto serialize_varint(S& sink_impl, emt_size_t len) -> std::optional<typename S::Error> {
    unsigned char bytes[((sizeof(emt_size_t) * 8) + 6) / 7];

    emt_size_t remaining = len;
    for (size_t i = 0; i < sizeof(bytes); i++) {
        bytes[i] = static_cast<unsigned char>(remaining) & 0x7F;

        remaining >>= 7;
        if (remaining == 0) {
            return sink_impl.out(bytes, i + 1);
        }
        bytes[i] |= 0x80;
    }
    assert(false);
    return std::nullopt;
}

/// Emits `val` the way a value of type `T` appears in the runtime stream: length-prefixed types
/// are preceded by their element count, null-terminated types are followed by their terminator.
/// Used for top-level arguments as well as for the elements of containers.
template <typename T, typename S>
auto emit_value(S& sink_impl, const T& val) -> std::optional<typename S::Error> {
    if constexpr (std::holds_alternative<LengthPrefixed>(Trace<T>::size_type)) {
        auto error = serialize_varint(sink_impl, Trace<T>::size(val));
        if (error.has_value()) {
            return error;
        }
    }
    auto error = Trace<T>::serialize(val, sink_impl);
    if (error.has_value()) {
        return error;
    }

    if constexpr (std::holds_alternative<NullTerminated>(Trace<T>::size_type)) {
        std::array<unsigned char, std::get<NullTerminated>(Trace<T>::size_type).terminator_length>
            null_bytes{};
        return sink_impl.out(null_bytes.data(), sizeof(null_bytes));
    }
    return std::nullopt;
}

} // namespace internal

/// Emits each of `fields` the way a value of its type appears in the runtime stream, i.e. preceded
/// by its length, or followed by its terminator if its `Trace` requires that. Meant for the
/// `serialize` functions of composite types that emit their children one by one, e.g. the fields
/// of a struct whose memory isn't emitted as a whole. Stops at the first error.
template <typename S, typename... T>
    requires(Traceable<T> && ...)
auto emit_fields(S& sink_impl, const T&... fields) -> std::optional<typename S::Error> {
    std::optional<typename S::Error> error;
    (void) ((error = internal::emit_value<T>(sink_impl, fields), !error.has_value()) && ...);
    return error;
}

/// The number of bytes that every value of type `T` occupies in the runtime stream (including the
/// padding of its descendants), or `std::nullopt` if that depends on the value. A simple `Trace`,
/// which emits the memory of a value as a whole, must describe exactly `sizeof(T)` bytes.
template <typename T>
    requires(Traceable<T>)
constexpr auto fixed_stream_size() -> std::optional<emt_size_t> {
    if constexpr (!std::holds_alternative<StaticSize>(Trace<T>::size_type)) {
        return std::nullopt;
    } else {
        constexpr emt_size_t count = std::get<StaticSize>(Trace<T>::size_type).size;
        if constexpr (std::same_as<typename Trace<T>::Children, Ts<>>) {
            return count;
        } else {
            std::optional<emt_size_t> element_size = emt_size_t{0};
            internal::for_ts<typename Trace<T>::Children>([&]<typename C>() -> void {
                const std::optional<emt_size_t> child_size = fixed_stream_size<typename C::Type>();
                if (element_size.has_value() && child_size.has_value()) {
                    element_size = *element_size + *child_size + C::padding;
                } else {
                    element_size = std::nullopt;
                }
            });
            if (!element_size.has_value()) {
                return std::nullopt;
            }
            return count * *element_size;
        }
    }
}

template <typename T>
    requires(Traceable<T>)
struct Trace<std::vector<T>> {
    using Children = Ts<Child<T>>;
    static constexpr StringLiteral type_id = "list";
    static constexpr SizeType size_type = LengthPrefixed{};
    static constexpr bool simple = false;
    template <typename S>
    static auto serialize(const std::vector<T>& vec, S& sink_impl)
        -> std::optional<typename S::Error> {
        return Trace<std::span<T>>::serialize(std::span<const T>{vec}, sink_impl);
    }
    static auto size(const std::vector<T>& vec) -> emt_size_t { return vec.size(); }
};

static_assert(Traceable<std::vector<int>>);

template <typename T, size_t N>
    requires(Traceable<T>)
struct Trace<T[N]> {
    using Children = Ts<Child<T>>;
    static constexpr StringLiteral type_id = "list";
    static constexpr SizeType size_type = StaticSize{N};
    static constexpr bool simple = Trace<T>::simple;
    template <typename S>
    static auto serialize(const T* data, S& sink_impl) -> std::optional<typename S::Error> {
        if constexpr (Trace<T>::simple) {
            return sink_impl.out(data, sizeof(T) * N);
        }

        for (size_t i = 0; i < N; i++) {
            auto error = internal::emit_value<T>(sink_impl, data[i]);
            if (error.has_value()) {
                return error;
            }
        }
        return std::nullopt;
    }
    static auto size(const T*) -> emt_size_t { return N; }
};

static_assert(Traceable<int[10]>);

template <typename T, size_t N>
    requires(Traceable<T>)
struct Trace<std::array<T, N>> {
    using Children = Ts<Child<T>>;
    static constexpr StringLiteral type_id = "list";
    static constexpr SizeType size_type = StaticSize{N};
    static constexpr bool simple = Trace<T>::simple;
    template <typename S>
    static auto serialize(const std::array<T, N>& arr, S& sink_impl)
        -> std::optional<typename S::Error> {
        if constexpr (Trace<T>::simple) {
            return sink_impl.out(arr.data(), sizeof(T) * N);
        }

        for (const T& el : arr) {
            auto error = internal::emit_value<T>(sink_impl, el);
            if (error.has_value()) {
                return error;
            }
        }
        return std::nullopt;
    }
    static auto size(const std::array<T, N>&) -> emt_size_t { return N; }
};

static_assert(Traceable<std::array<int, 10>>);
static_assert(fixed_stream_size<int>() == sizeof(int));
static_assert(fixed_stream_size<int[10]>() == sizeof(int[10]));
static_assert(fixed_stream_size<std::array<std::array<short, 3>, 2>>() == 6 * sizeof(short));
static_assert(!fixed_stream_size<std::vector<int>>().has_value());
static_assert(!fixed_stream_size<std::array<std::string, 2>>().has_value());

template <typename T>
    requires(Traceable<T>)
struct Trace<std::span<T>> {
    using Children = Ts<Child<T>>;
    static constexpr StringLiteral type_id = "list";
    static constexpr SizeType size_type = LengthPrefixed{};
    static constexpr bool simple = false;
    template <typename S>
    static auto serialize(const std::span<const T>& slice, S& sink_impl)
        -> std::optional<typename S::Error> {
        if constexpr (Trace<T>::simple) {
            return sink_impl.out(slice.data(), sizeof(T) * slice.size());
        }

        for (const T& el : slice) {
            auto error = internal::emit_value<T>(sink_impl, el);
            if (error.has_value()) {
                return error;
            }
        }
        return std::nullopt;
    }
    static auto size(const std::span<T>& slice) -> emt_size_t { return slice.size(); }
};

static_assert(Traceable<std::span<int>>);

template <typename R>
    requires(
        std::ranges::sized_range<const R> &&
        Traceable<std::remove_cvref_t<std::ranges::range_reference_t<const R>>> &&
        std::ranges::contiguous_range<const R> &&
        Trace<std::remove_cvref_t<std::ranges::range_reference_t<const R>>>::simple
    )
struct Trace<R> {
    using T = std::remove_cvref_t<std::ranges::range_reference_t<const R>>;

    using Children = Ts<Child<T>>;
    static constexpr StringLiteral type_id = "list";
    static constexpr SizeType size_type = LengthPrefixed{};
    static constexpr bool simple = false;
    template <typename S>
    static auto serialize(const R& range, S& sink_impl) -> std::optional<typename S::Error> {
        return sink_impl.out(std::ranges::data(range), sizeof(T) * std::ranges::size(range));
    }
    static auto size(const R& range) -> emt_size_t { return std::ranges::size(range); }
};

template <typename R>
    requires(
        std::ranges::sized_range<const R> &&
        Traceable<std::remove_cvref_t<std::ranges::range_reference_t<const R>>>
    )
struct Trace<R> {
    using T = std::remove_cvref_t<std::ranges::range_reference_t<const R>>;

    using Children = Ts<Child<T>>;
    static constexpr StringLiteral type_id = "list";
    static constexpr SizeType size_type = LengthPrefixed{};
    static constexpr bool simple = false;
    template <typename S>
    static auto serialize(const R& range, S& sink_impl) -> std::optional<typename S::Error> {
        for (const T& el : range) {
            auto error = internal::emit_value<T>(sink_impl, el);
            if (error.has_value()) {
                return error;
            }
        }
        return std::nullopt;
    }
    static auto size(const R& range) -> emt_size_t { return std::ranges::size(range); }
};

namespace internal {

template <typename S, typename T>
    requires(IsOpt<T>)
auto emit_arg(S&, const T&) -> std::optional<typename S::Error> {
    return std::nullopt;
}

template <typename S, typename T>
    requires(Traceable<T>)
auto emit_arg(S& sink_impl, const T& arg) -> std::optional<typename S::Error> {
    return emit_value<T>(sink_impl, arg);
}

static_assert(std::same_as<AllTypes<int>, Ts<int>>);
static_assert(std::same_as<AllTypes<int, int>, Ts<int, int>>);
static_assert(std::same_as<AllTypes<std::vector<int>>, Ts<std::vector<int>, Child<int>>>);
static_assert(std::same_as<AllTypes<int, std::vector<int>>, Ts<int, std::vector<int>, Child<int>>>);
static_assert(std::same_as<AllTypes<std::vector<int>, int>, Ts<std::vector<int>, Child<int>, int>>);
static_assert(std::same_as<
              AllTypes<std::vector<int>, std::vector<int>>,
              Ts<std::vector<int>, Child<int>, std::vector<int>, Child<int>>>);
static_assert(std::same_as<
              AllTypes<std::vector<std::vector<int>>>,
              Ts<std::vector<std::vector<int>>, Child<std::vector<int>>, Child<int>>>);

template <typename... Args>
    requires((IsOpt<Args> || Traceable<Args>) && ...)
constexpr auto get_num_descendants() -> emt_size_t {
    emt_size_t n_descendants = 0;

    for_ts<AllTypes<Args...>>([&]<typename T>() -> void {
        if constexpr (IsChild<T>) {
            n_descendants += 1;
        }
    });

    return n_descendants;
}

static_assert(get_num_descendants<int>() == 0);
static_assert(get_num_descendants<int, char, long>() == 0);
static_assert(get_num_descendants<std::vector<int>>() == 1);
static_assert(get_num_descendants<int, std::vector<int>>() == 1);
static_assert(get_num_descendants<std::vector<int>, std::vector<int>>() == 2);
static_assert(get_num_descendants<std::vector<std::vector<int>>>() == 2);
static_assert(get_num_descendants<int, OptFormatter<EMT_PY_FORMAT>>() == 0);

template <typename... Args>
    requires((IsOpt<Args> || Traceable<Args>) && ...)
constexpr auto get_num_children() -> emt_size_t {
    emt_size_t n_children = 0;
    for_types<Args...>([&]<typename T>() -> void {
        if constexpr (!IsOpt<T>) {
            for_ts<typename Trace<T>::Children>([&]<typename C>() -> void { n_children++; });
        }
    });
    return n_children;
}

static_assert(get_num_children<int>() == 0);
static_assert(get_num_children<int, char, long>() == 0);
static_assert(get_num_children<std::vector<int>>() == 1);
static_assert(get_num_children<int, std::vector<int>>() == 1);
static_assert(get_num_children<std::vector<int>, std::vector<int>>() == 2);
static_assert(get_num_children<std::vector<std::vector<int>>>() == 1);
static_assert(get_num_children<int, OptFormatter<EMT_PY_FORMAT>>() == 0);
static_assert(get_num_children<int, OptThrow<true>>() == 0);

template <typename... Args>
    requires((IsOpt<Args> || Traceable<Args>) && ...)
constexpr auto get_num_type_strings() -> emt_size_t {
    return get_num_non_opt_args<Args...>() + (get_num_descendants<Args...>() * 2);
}

static_assert(get_num_type_strings<int>() == 1);
static_assert(get_num_type_strings<int, int>() == 2);
static_assert(get_num_type_strings<std::vector<int>>() == 3);
static_assert(get_num_type_strings<int, std::vector<int>>() == 4);
static_assert(get_num_type_strings<std::vector<std::vector<int>>>() == 5);
static_assert(get_num_type_strings<int, OptThrow<true>>() == 1);
static_assert(get_num_type_strings<int, int, OptSink<int&>>() == 2);

template <typename... Args>
    requires((IsOpt<Args> || Traceable<Args>) && ...)
constexpr auto get_type_string_length() -> emt_size_t {
    emt_size_t len = 0;

    for_ts<AllTypes<Args...>>([&]<typename T>() constexpr -> void {
        if constexpr (IsChild<T>) {
            len += sizeof(T::lit.value);
        }
        using Trce = GetTrace<T>;
        len += sizeof(Trce::type_id.value);
    });

    return len;
}

template <typename... Args>
    requires((IsOpt<Args> || Traceable<Args>) && ...)
constexpr auto get_type_layout_len() -> emt_size_t {
    return 7 + (get_num_non_opt_args<Args...>() * 5) + (get_num_descendants<Args...>() * 6);
}

static_assert(get_type_layout_len<int>() == 12);
static_assert(get_type_layout_len<int, int>() == 17);
static_assert(get_type_layout_len<std::vector<int>>() == 18);
static_assert(get_type_layout_len<int, OptThrow<true>>() == 12);
static_assert(get_type_layout_len<int, OptThrow<true>, std::vector<int>>() == 23);

template <typename... Args>
    requires((IsOpt<Args> || Traceable<Args>) && ...)
constexpr auto get_layout(
    emt_size_t formatter_id,
    emt_size_t source_line,
    emt_size_t fmt_offset,
    emt_size_t type_strings_offset,
    emt_size_t file_offset
) -> std::array<emt_size_t, get_type_layout_len<Args...>()> {
    std::array<emt_size_t, get_type_layout_len<Args...>()> arr{
        EMT_RUNTIME_DATA_TRACE_VERSION_MAJOR, EMT_RUNTIME_DATA_TRACE_VERSION_MINOR,
        get_num_non_opt_args<Args...>(), fmt_offset
    };

    emt_size_t index = type_strings_offset;
    emt_size_t i = 4;

    for_ts<AllTypes<Args...>>([&]<typename T>() constexpr -> void {
        arr[i] = index;
        if constexpr (IsChild<T>) {
            index += sizeof(T::lit.value);
            i++;
        }

        using Trce = GetTrace<T>;
        arr[i] = index;
        if (std::holds_alternative<StaticSize>(Trce::size_type)) {
            arr[i + 1] = std::get<StaticSize>(Trce::size_type).size;
            arr[i + 2] = EMT_FLAG_STATIC;
        } else if (std::holds_alternative<LengthPrefixed>(Trce::size_type)) {
            arr[i + 1] = 0;
            arr[i + 2] = EMT_FLAG_LENGTH_PREFIXED;
        } else if (std::holds_alternative<NullTerminated>(Trce::size_type)) {
            arr[i + 1] = std::get<NullTerminated>(Trce::size_type).terminator_length;
            arr[i + 2] = EMT_FLAG_NULL_TERMINATED;
        } else {
            arr[i + 1] = 0;
            arr[i + 2] = 0;
        }
        arr[i + 3] = 0;
        if constexpr (IsChild<T>) {
            arr[i + 3] = T::padding;
            arr[i + 4] = get_num_children<typename T::Type>();
        } else {
            arr[i + 4] = get_num_children<T>();
        }

        index += sizeof(Trce::type_id.value);
        i += 5;
    });

    arr[i] = formatter_id;
    arr[i + 1] = file_offset;
    arr[i + 2] = source_line;

    return arr;
}

template <StringLiteral fmt, StringLiteral file_, typename... Args>
    requires((IsOpt<Args> || Traceable<Args>) && ...)
struct FormatInfo {
    unsigned char frameing[14];
    emt_size_t record_size;
    emt_size_t endianness_probe;
    emt_size_t layout[get_type_layout_len<Args...>()];
    char format[sizeof(fmt)];
    char type_strings[get_type_string_length<Args...>() + 1];
    char file[sizeof(file_)];
};

template <
    char T0,
    char T1,
    char T2,
    char T3,
    unsigned char MAJOR,
    unsigned char MINOR,
    StringLiteral fmt,
    StringLiteral file_,
    typename... Args>
    requires((IsOpt<Args> || Traceable<Args>) && ...)
consteval auto make_record_info(emt_size_t formatter_id, emt_size_t source_line)
    -> FormatInfo<fmt, file_, Args...> {
    using FmtInfo = FormatInfo<fmt, file_, Args...>;

    FmtInfo fmt_info{
        .frameing =
            {'E', 'M', 'T', 10, offsetof(FmtInfo, record_size), offsetof(FmtInfo, layout),
             offsetof(FmtInfo, endianness_probe), sizeof(emt_size_t), MAJOR, MINOR, T0, T1, T2, T3},
        .record_size = sizeof(FmtInfo),
        .endianness_probe = EMT_ENDIANNESS_PROBE,
        .layout = {0},
        .format = {0},
        .type_strings = {0},
        .file = {0},
    };

    for (emt_size_t i = 0; i < sizeof(fmt.value); i++) {
        fmt_info.format[i] = fmt.value[i];
    }

    auto layout = get_layout<Args...>(
        formatter_id, source_line, offsetof(FmtInfo, format), offsetof(FmtInfo, type_strings),
        offsetof(FmtInfo, file)
    );

    for (emt_size_t i = 0; i < layout.size(); i++) {
        fmt_info.layout[i] = layout[i];
    }

    emt_size_t index = 0;
    for_ts<AllTypes<Args...>>([&]<typename T>() constexpr -> void {
        if constexpr (IsChild<T>) {
            for (emt_size_t i = 0; i < sizeof(T::lit.value); i++) {
                fmt_info.type_strings[index] = T::lit.value[i];
                index++;
            }
        }

        using Trce = GetTrace<T>;
        for (emt_size_t i = 0; i < sizeof(Trce::type_id); i++) {
            fmt_info.type_strings[index] = Trce::type_id.value[i];
            index++;
        }
    });

    for (emt_size_t i = 0; i < sizeof(file_.value); i++) {
        fmt_info.file[i] = file_.value[i];
    }

    return fmt_info;
}

template <StringLiteral fmt, StringLiteral file_, typename... Args>
    requires((IsOpt<Args> || Traceable<Args>) && ...)
consteval auto make_format_info(emt_size_t formatter_id, emt_size_t source_line)
    -> FormatInfo<fmt, file_, Args...> {
    return make_record_info<
        'T', 'R', 'C', 'E', EMT_TRACE_VERSION_MAJOR, EMT_TRACE_VERSION_MINOR, fmt, file_, Args...>(
        formatter_id, source_line
    );
}

template <StringLiteral fmt, StringLiteral file_, typename... Args>
    requires((IsOpt<Args> || Traceable<Args>) && ...)
consteval auto make_packet_header_info_impl(emt_size_t formatter_id, emt_size_t source_line)
    -> FormatInfo<fmt, file_, Args...> {
    return make_record_info<
        'P', 'H', 'D', 'R', EMT_PACKET_HEADER_VERSION_MAJOR, EMT_PACKET_HEADER_VERSION_MINOR, fmt,
        file_, Args...>(formatter_id, source_line);
}

template <StringLiteral fmt>
class PyFormatValidator {
    static constexpr auto n = sizeof(fmt.value);

    const emt_size_t n_args;

    bool manual_field_numbering = false;
    bool auto_field_numbering = false;
    emt_size_t n_fields = 0;
    emt_size_t i = 0;

    [[nodiscard]] constexpr auto is_numeric() const -> bool {
        return fmt.value[i] >= '0' && fmt.value[i] <= '9';
    }

    constexpr auto parse_number() -> emt_size_t {
        emt_size_t number = 0;
        for (emt_size_t j = 0; i < n; i++, j++) {
            if (!is_numeric()) {
                return number;
            }
            number *= 10;
            number += static_cast<emt_size_t>(fmt.value[i] - '0');
        }
        return number;
    }

    constexpr auto validate_replacement() -> void {
        if (is_numeric()) {
            if (auto_field_numbering) {
                i = n + 1;
                return;
            }
            if (parse_number() >= n_args) {
                i = n + 1;
                return;
            }
            manual_field_numbering = true;
        } else {
            if (manual_field_numbering) {
                i = n + 1;
                return;
            }
            auto_field_numbering = true;
        }
    }

    constexpr auto parse_inner_replacement() -> void {
        validate_replacement();

        for (; i < n; i++) {
            if (fmt.value[i] == '}') {
                n_fields++;
                return;
            }
        }
    }

    constexpr auto parse_spec() -> void {
        for (; i < n; i++) {
            if (fmt.value[i] == '}') {
                n_fields++;
                i++;
                return;
            }
            if (fmt.value[i] == '{') {
                i++;
                parse_inner_replacement();
            }
        }
    }

    constexpr auto parse_replacement() -> void {
        validate_replacement();

        for (; i < n; i++) {
            if (fmt.value[i] == '}') {
                n_fields += 1;
                return;
            }
            if (fmt.value[i] == ':') {
                i++;
                parse_spec();
                return;
            }
        }
    }

    constexpr PyFormatValidator(emt_size_t n_args) : n_args(n_args) {}

    constexpr auto do_validate() -> bool {
        for (; i < n; i++) {
            if (fmt.value[i] == '{') {
                if (i + 1 == n) {
                    return false;
                }
                if (fmt.value[i + 1] == '{') {
                    i++;
                    continue;
                }
                i++;
                parse_replacement();
            } else if (fmt.value[i] == '}') {
                if (i + 1 == n) {
                    return false;
                }
                if (fmt.value[i + 1] != '}') {
                    return false;
                }
                i++;
            }
        }

        if (auto_field_numbering && n_fields > n_args) {
            return false;
        }

        return (i <= n);
    }

public:
    [[nodiscard]] static constexpr auto validate(emt_size_t n_args) -> bool {
        return PyFormatValidator<fmt>{n_args}.do_validate();
    }
};

static_assert(PyFormatValidator<"">::validate(0));
static_assert(PyFormatValidator<"">::validate(1));
static_assert(PyFormatValidator<"">::validate(2));
static_assert(PyFormatValidator<"">::validate(1 << 15));

static_assert(!PyFormatValidator<"{">::validate(0));
static_assert(!PyFormatValidator<"}">::validate(0));
static_assert(!PyFormatValidator<"{}">::validate(0));
static_assert(!PyFormatValidator<"{{}">::validate(0));

static_assert(PyFormatValidator<"{{">::validate(0));
static_assert(PyFormatValidator<"}}">::validate(0));

static_assert(PyFormatValidator<"{}">::validate(1));
static_assert(PyFormatValidator<"{:}">::validate(1));
static_assert(PyFormatValidator<"{}{}">::validate(2));
static_assert(PyFormatValidator<"{}{}{}{}">::validate(4));
static_assert(PyFormatValidator<"{} {} {} {} {}">::validate(5));

static_assert(PyFormatValidator<"{0} {0} {0} {0} {0}">::validate(1));
static_assert(!PyFormatValidator<"{0} {0} {0} {0} {0}">::validate(0));

static_assert(!PyFormatValidator<"{7}">::validate(7));
static_assert(PyFormatValidator<"{7}">::validate(8));

static_assert(PyFormatValidator<"{12345}">::validate(20000));

static_assert(!PyFormatValidator<"{:{}}">::validate(1));
static_assert(PyFormatValidator<"{:{}}">::validate(2));
static_assert(!PyFormatValidator<"{:{0}}">::validate(2));
static_assert(!PyFormatValidator<"{0:{}}">::validate(2));
static_assert(PyFormatValidator<"{0:{0}}">::validate(1));

template <StringLiteral l>
constexpr auto validate_c_style_format(emt_size_t n_args) -> bool {
    constexpr auto n = sizeof(l.value);
    emt_size_t n_format_specs = 0;

    for (emt_size_t i = 0; i < n; i++) {
        if (l.value[i] != '%') {
            continue;
        }
        if (i + 1 == n) {
            return false;
        }
        i++;

        if (l.value[i] != '%') {
            n_format_specs++;
        }
    }

    return n_format_specs == n_args;
}

static_assert(!validate_c_style_format<"%">(0));
static_assert(validate_c_style_format<"%%">(0));

static_assert(!validate_c_style_format<"%d">(0));
static_assert(!validate_c_style_format<"%d">(2));
static_assert(validate_c_style_format<"%d">(1));

template <StringLiteral fmt, typename... Args>
constexpr auto format_string_ok(emt_size_t formatter_id) -> bool {
    emt_size_t n_non_opt_args = get_num_non_opt_args<Args...>();

    switch (formatter_id) {
    case EMT_RAW_FORMAT:
        return n_non_opt_args == 0;
    case EMT_PY_FORMAT:
        return PyFormatValidator<fmt>::validate(n_non_opt_args);
    case EMT_C_STYLE_FORMAT:
        return validate_c_style_format<fmt>(n_non_opt_args);
    case EMT_NO_FORMAT:
    default:
        return true;
    }
}

template <bool throw_on_error, typename S, typename... Args>
    requires(IsSink<S> && ((IsOpt<Args> || Traceable<Args>) && ...))
[[nodiscard]] auto emit_trace(const void* record, S&& sink, const Args&... args)
    -> std::conditional_t<
        throw_on_error || std::same_as<SinkError<S>, Infallible>,
        void,
        std::optional<SinkError<S>>> {
    Sink<S> sink_impl{std::forward<S>(sink), record, 0}; // todo fix total_size
    using Error = SinkError<S>;

    // Each step is only performed if all the previous ones succeeded.
    std::optional<Error> error = sink_impl.begin();

    if (!error.has_value()) {
        error = Sink<S>::out_ptr(sink_impl, record);
    }

    if (!error.has_value()) {
        (void) ((error = emit_arg(sink_impl, args), error.has_value()) || ...);
    }

    if (!error.has_value()) {
        error = std::move(sink_impl).finish();
    }

    if constexpr (!std::same_as<Error, Infallible>) {
        if constexpr (throw_on_error) {
            if (error.has_value()) {
                throw TraceException<Error>{std::move(error.value())};
            }
        } else {
            return error;
        }
    }
}

} // namespace internal

template <>
struct Sink<std::vector<unsigned char>&> {
    std::vector<unsigned char>& buffer;
    using Error = Infallible;
    static constexpr unsigned char encoding_id = EMT_ENCODING_NONE;
    static constexpr emt_size_t ptr_width = EMT_DEFAULT_PTR_WIDTH;
    static constexpr unsigned char alignment_power = EMT_DEFAULT_ALIGNMENT_POWER;
    static constexpr unsigned char ptr_encoding_id = EMT_DEFAULT_PTR_ENCODING;

    Sink(std::vector<unsigned char>& vec, const void*, emt_size_t) : buffer(vec) {}

    [[nodiscard]]
    static auto begin() -> std::optional<Error> {
        return std::nullopt;
    }

    template <typename SI>
    [[nodiscard]] static auto out_ptr(SI&& sink_impl, const void* record)
        -> std::optional<typename std::remove_reference_t<SI>::Error> {
        return internal::out_pointer<ptr_encoding_id>(
            std::forward<SI>(sink_impl), record, &::g_emt_default_magic, ptr_width, alignment_power
        );
    }

    [[nodiscard]]
    auto out(const void* data, emt_size_t size) -> std::optional<Error> {
        if (size == 0) {
            // data may be null (e.g. for an empty vector), which memcpy doesn't accept
            return std::nullopt;
        }
        buffer.resize(buffer.size() + size);
        std::memcpy(buffer.data() + buffer.size() - size, data, size);

        return std::nullopt;
    }

    [[nodiscard]]
    static auto finish() -> std::optional<Error> {
        return std::nullopt;
    }
};

static_assert(IsSink<std::vector<unsigned char>&>);
static_assert(IsSink<ChangePtr<1, 1, std::vector<unsigned char>>&>);
static_assert(IsSink<Cobs<std::vector<unsigned char>>&>);

static constexpr emt_size_t auto_fmt = static_cast<emt_size_t>(-1);

namespace internal {

struct NoHeaderArgs {
    constexpr auto operator()() const noexcept -> void {}
};

template <typename T>
struct IsStdTupleImpl {
    static constexpr bool value = false;
};

template <typename... Ts>
struct IsStdTupleImpl<std::tuple<Ts...>> {
    static constexpr bool value = true;
};

template <typename T>
concept IsStdTuple = IsStdTupleImpl<T>::value;

template <typename R>
struct HeaderArgsTupleImpl {
    using Type = std::tuple<std::remove_cvref_t<R>>;
};

template <>
struct HeaderArgsTupleImpl<void> {
    using Type = std::tuple<>;
};

template <typename... Ts>
struct HeaderArgsTupleImpl<std::tuple<Ts...>> {
    using Type = std::tuple<std::remove_cvref_t<Ts>...>;
};

template <typename R>
using HeaderArgsTuple = HeaderArgsTupleImpl<std::remove_cvref_t<R>>::Type;

template <typename Tuple>
struct HeaderArgsTraceableImpl {
    static constexpr bool value = false;
};

template <typename... Ts>
struct HeaderArgsTraceableImpl<std::tuple<Ts...>> {
    static constexpr bool value = (Traceable<Ts> && ...);
};

template <typename Tuple>
concept HeaderArgsTraceable = HeaderArgsTraceableImpl<Tuple>::value;

template <emt_size_t formatter, typename Tuple>
constexpr auto resolve_header_formatter() -> emt_size_t {
    if constexpr (formatter == auto_fmt) {
        return std::tuple_size_v<Tuple> == 0 ? EMT_NO_FORMAT : EMT_PY_FORMAT;
    } else {
        return formatter;
    }
}

template <StringLiteral fmt, typename Tuple>
struct HeaderFormatCheck;

template <StringLiteral fmt, typename... Ts>
struct HeaderFormatCheck<fmt, std::tuple<Ts...>> {
    static constexpr auto ok(emt_size_t formatter_id) -> bool {
        return format_string_ok<fmt, Ts...>(formatter_id);
    }
};

template <StringLiteral fmt, typename Tuple>
constexpr auto header_format_ok(emt_size_t formatter_id) -> bool {
    return HeaderFormatCheck<fmt, Tuple>::ok(formatter_id);
}

template <StringLiteral fmt, StringLiteral file_, typename Tuple>
struct HeaderRecordMakerImpl;

template <StringLiteral fmt, StringLiteral file_, typename... Ts>
struct HeaderRecordMakerImpl<fmt, file_, std::tuple<Ts...>> {
    static consteval auto make(emt_size_t formatter_id, emt_size_t source_line) -> auto {
        return make_packet_header_info_impl<fmt, file_, Ts...>(formatter_id, source_line);
    }
};

template <StringLiteral fmt, StringLiteral file, typename Tuple>
consteval auto make_packet_header_info(emt_size_t formatter_id, emt_size_t source_line) -> auto {
    return HeaderRecordMakerImpl<fmt, file, Tuple>::make(formatter_id, source_line);
}

template <typename Tuple>
constexpr auto header_min_size() -> emt_size_t {
    emt_size_t size = 0;
    for_ts<Tuple>([&]<typename T>() -> void { size += fixed_stream_size<T>().value_or(0); });

    return size;
}

template <typename InnerSink>
struct PacketHeaderDimensions {};

template <typename InnerSink>
    requires requires {
        std::integral_constant<unsigned char, InnerSink::encoding_id>{};
        std::integral_constant<emt_size_t, InnerSink::ptr_width>{};
        std::integral_constant<unsigned char, InnerSink::alignment_power>{};
    }
struct PacketHeaderDimensions<InnerSink> {
    static constexpr unsigned char encoding_id = InnerSink::encoding_id;
    static constexpr emt_size_t ptr_width = InnerSink::ptr_width;
    static constexpr unsigned char alignment_power = InnerSink::alignment_power;
};

template <typename Provider, typename InnerSink>
auto emit_header_from_provider(Provider& provider, InnerSink& inner)
    -> std::optional<typename InnerSink::Error> {
    using RawResult = std::invoke_result_t<Provider&>;
    if constexpr (std::same_as<RawResult, void>) {
        provider();
        return std::nullopt;
    } else if constexpr (IsStdTuple<std::remove_cvref_t<RawResult>>) {
        auto values = provider();
        return std::apply(
            [&](const auto&... elems) -> std::optional<typename InnerSink::Error> {
                return emit_fields(inner, elems...);
            },
            values
        );
    } else {
        auto value = provider();
        return emit_value<std::remove_cvref_t<RawResult>>(inner, value);
    }
}

} // namespace internal

/// A sink wrapper that prepends a runtime packet header to every trace event.
///
/// `provider` is invoked once per event inside `begin()` (after the inner sink has started its
/// frame / acquired any lock) and must return `void`, a single `Traceable` value, or a
/// `std::tuple` of `Traceable` values. Those values are emitted into `inner` before the record
/// pointer and trace arguments.
///
/// When used with `MTRACE_MAGIC(...)`, the matching `PHDR` record is automatically placed in
/// `.emtmeta` and the `MGIC` record's packet-header flag is set.
template <StringLiteral fmt, emt_size_t formatter, typename F, typename S = StdoutSink>
    requires(
        (IsSink<S> || IsSink<S&>) && !internal::sink_has_packet_header<S>() &&
        !internal::sink_has_packet_header<S&>() && std::invocable<F&> &&
        internal::HeaderArgsTraceable<internal::HeaderArgsTuple<std::invoke_result_t<F&>>>
    )
struct PacketHeader {
    using ArgsTuple = internal::HeaderArgsTuple<std::invoke_result_t<F&>>;
    static constexpr emt_size_t formatter_id =
        internal::resolve_header_formatter<formatter, ArgsTuple>();
    static_assert(
        internal::header_format_ok<fmt, ArgsTuple>(formatter_id),
        "packet header format string does not match the provider's return type(s)"
    );

    F provider;
    S inner;
};

template <StringLiteral fmt, emt_size_t formatter, typename F, typename S>
    requires(IsSink<S&>)
struct Sink<PacketHeader<fmt, formatter, F, S>&> : internal::PacketHeaderDimensions<Sink<S&>> {
    using HeaderType = PacketHeader<fmt, formatter, F, S>;
    using ArgsTuple = HeaderType::ArgsTuple;
    using Error = Sink<S&>::Error;
    static constexpr unsigned char ptr_encoding_id = Sink<S&>::ptr_encoding_id;
    static constexpr bool has_packet_header = true;
    static constexpr emt_size_t header_min_size = internal::header_min_size<ArgsTuple>();

    template <StringLiteral file_>
    [[nodiscard]] static consteval auto make_header_record(emt_size_t source_line) -> auto {
        return internal::make_packet_header_info<fmt, file_, ArgsTuple>(
            HeaderType::formatter_id, source_line
        );
    }

    Sink(HeaderType& sink, const void* record, emt_size_t total_size)
        : provider(sink.provider), inner{sink.inner, record, total_size + header_min_size} {}

    [[nodiscard]] auto begin() -> std::optional<Error> {
        if (auto err = inner.begin()) {
            return err;
        }
        return internal::emit_header_from_provider(provider, inner);
    }

    template <typename SI>
    [[nodiscard]] static auto out_ptr(SI&& sink_impl, const void* record)
        -> std::optional<typename std::remove_reference_t<SI>::Error> {
        return Sink<S&>::out_ptr(std::forward<SI>(sink_impl), record);
    }

    [[nodiscard]] auto out(const void* data, emt_size_t size) -> std::optional<Error> {
        return inner.out(data, size);
    }

    [[nodiscard]] auto finish() && -> std::optional<Error> { return std::move(inner).finish(); }

private:
    F& provider;
    Sink<S&> inner;
};

template <StringLiteral fmt, emt_size_t formatter, typename F, typename S>
    requires(IsSink<S>)
struct Sink<PacketHeader<fmt, formatter, F, S>> : internal::PacketHeaderDimensions<Sink<S>> {
    using HeaderType = PacketHeader<fmt, formatter, F, S>;
    using ArgsTuple = HeaderType::ArgsTuple;
    using Error = Sink<S>::Error;
    static constexpr unsigned char ptr_encoding_id = Sink<S>::ptr_encoding_id;
    static constexpr bool has_packet_header = true;
    static constexpr emt_size_t header_min_size = internal::header_min_size<ArgsTuple>();

    template <StringLiteral file_>
    [[nodiscard]] static consteval auto make_header_record(emt_size_t source_line) -> auto {
        return internal::make_packet_header_info<fmt, file_, ArgsTuple>(
            HeaderType::formatter_id, source_line
        );
    }

    Sink(HeaderType&& sink, const void* record, emt_size_t total_size)
        : provider(std::move(sink.provider)),
          inner{std::forward<S>(sink.inner), record, total_size + header_min_size} {}

    [[nodiscard]] auto begin() -> std::optional<Error> {
        if (auto err = inner.begin()) {
            return err;
        }
        return internal::emit_header_from_provider(provider, inner);
    }

    template <typename SI>
    [[nodiscard]] static auto out_ptr(SI&& sink_impl, const void* record)
        -> std::optional<typename std::remove_reference_t<SI>::Error> {
        return Sink<S>::out_ptr(std::forward<SI>(sink_impl), record);
    }

    [[nodiscard]] auto out(const void* data, emt_size_t size) -> std::optional<Error> {
        return inner.out(data, size);
    }

    [[nodiscard]] auto finish() && -> std::optional<Error> { return std::move(inner).finish(); }

private:
    F provider;
    Sink<S> inner;
};

/// Create a static (zero-argument) packet header sink wrapping `StdoutSink`.
template <StringLiteral fmt, emt_size_t formatter = auto_fmt>
[[nodiscard]] constexpr auto with_header() -> PacketHeader<fmt, formatter, internal::NoHeaderArgs> {
    return {{}, {}};
}

/// Create a static (zero-argument) packet header sink wrapping `sink`.
template <StringLiteral fmt, emt_size_t formatter = auto_fmt, typename S>
    requires(!std::invocable<S&> && (IsSink<S> || IsSink<S&>) )
[[nodiscard]] constexpr auto with_header(S&& sink) -> PacketHeader<
    fmt,
    formatter,
    internal::NoHeaderArgs,
    std::conditional_t<std::is_lvalue_reference_v<S>, S, std::remove_cvref_t<S>>> {
    return {{}, std::forward<S>(sink)};
}

/// Create a packet header sink wrapping `StdoutSink` whose arguments come from `provider()`.
template <StringLiteral fmt, emt_size_t formatter = auto_fmt, typename F>
    requires(std::invocable<F&>)
[[nodiscard]] constexpr auto with_header(F&& provider)
    -> PacketHeader<fmt, formatter, std::remove_cvref_t<F>> {
    return {std::forward<F>(provider), {}};
}

/// Create a packet header sink wrapping `sink` whose arguments come from `provider()`.
template <StringLiteral fmt, emt_size_t formatter = auto_fmt, typename F, typename S>
    requires(std::invocable<F&> && (IsSink<S> || IsSink<S&>) )
[[nodiscard]] constexpr auto with_header(F&& provider, S&& sink) -> PacketHeader<
    fmt,
    formatter,
    std::remove_cvref_t<F>,
    std::conditional_t<std::is_lvalue_reference_v<S>, S, std::remove_cvref_t<S>>> {
    return {std::forward<F>(provider), std::forward<S>(sink)};
}

static_assert(IsSink<PacketHeader<"[{}] ", auto_fmt, int (*)(), std::vector<unsigned char>>&>);
static_assert(IsSink<PacketHeader<"[static] ", auto_fmt, internal::NoHeaderArgs, Cobs<>>&>);

static constexpr internal::OptThrow<true> opt_throw = internal::OptThrow{};
static constexpr internal::OptThrow<false> opt_no_throw = internal::OptThrow<false>{};

template <emt_size_t formatter>
static constexpr internal::OptFormatter<formatter> opt_fmt = internal::OptFormatter<formatter>{};

static constexpr internal::OptFormatter<emt::py_fmt> opt_py_fmt =
    internal::OptFormatter<emt::py_fmt>{};

static constexpr internal::OptFormatter<emt::raw_fmt> opt_raw_fmt =
    internal::OptFormatter<emt::raw_fmt>{};

static constexpr internal::OptFormatter<emt::c_style_fmt> opt_c_style_fmt =
    internal::OptFormatter<emt::c_style_fmt>{};

static constexpr internal::OptFormatter<emt::no_fmt> opt_no_fmt =
    internal::OptFormatter<emt::no_fmt>{};

template <emt_size_t alignment>
    requires((alignment & (alignment - 1)) == 0)
static constexpr internal::OptAlignment<alignment> opt_align = internal::OptAlignment<alignment>{};

template <typename S>
constexpr auto opt_sink(S&& t) -> auto {
    using SinkRef = std::conditional_t<std::is_reference_v<S>, S, S&&>;
    return internal::OptSink<SinkRef>{std::forward<S>(t)};
}
static_assert(1 == get_sink(internal::OptSink{1}));
static_assert(2 == get_sink(internal::OptSink{1}, internal::OptSink{2}));
static_assert(std::same_as<decltype(internal::get_sink()), DefaultSink>);
static_assert(std::same_as<decltype(internal::get_sink(opt_sink(1))), int&&>);
static_assert(std::same_as<decltype(internal::get_sink(1, 2, opt_sink(1), 2)), int&&>);
static_assert(
    std::same_as<decltype(internal::get_sink(opt_sink(1), opt_sink(1U))), unsigned int&&>
);

template <typename S, S (*get_sink)(void) = nullptr>
    requires(IsSink<S> || IsSink<S&>)
struct GlobalSink {};

template <typename S, S (*get_sink)(void)>
    requires(get_sink != nullptr && IsSink<S>)
struct GlobalSink<S, get_sink> {
    using SinkImpl = Sink<S>;

    // Mirrors the value specialization's sink storage; holds the factory here.
    constinit static S (*inner_sink)();

    static auto begin(const void* record, emt_size_t total_size, void*) -> void {
        SinkImpl& sink_impl = *new (sink_impl_slot.data()) SinkImpl{get_sink(), record, total_size};

        auto error = sink_impl.begin();
        if constexpr (!std::same_as<typename SinkImpl::Error, Infallible>) {
            if (error.has_value()) {
                sink_impl.~SinkImpl();
                std::abort();
            }
        }
    }

    static auto out_ptr(const void* record, void (*)(const void*, emt_size_t, void*), void*)
        -> void {
        SinkImpl& sink_impl = *reinterpret_cast<SinkImpl*>(sink_impl_slot.data());

        auto error = SinkImpl::out_ptr(sink_impl, record);
        if constexpr (!std::same_as<typename SinkImpl::Error, Infallible>) {
            if (error.has_value()) {
                sink_impl.~SinkImpl();
                std::abort();
            }
        }
    }

    static auto out(const void* data, emt_size_t size, void*) -> void {
        SinkImpl& sink_impl = *reinterpret_cast<SinkImpl*>(sink_impl_slot.data());

        auto error = sink_impl.out(data, size);
        if constexpr (!std::same_as<typename SinkImpl::Error, Infallible>) {
            if (error.has_value()) {
                sink_impl.~SinkImpl();
                std::abort();
            }
        }
    }

    static auto finish(const void*, emt_size_t, void*) -> void {
        SinkImpl& sink_impl = *reinterpret_cast<SinkImpl*>(sink_impl_slot.data());

        auto error = std::move(sink_impl).finish();
        sink_impl.~SinkImpl(); // NOLINT(bugprone-use-after-move)
        if constexpr (!std::same_as<typename SinkImpl::Error, Infallible>) {
            if (error.has_value()) {
                std::abort();
            }
        }
    }

private:
    alignas(SinkImpl) static EMT_THREAD_LOCAL
        constinit std::array<unsigned char, sizeof(SinkImpl)> sink_impl_slot;
};

template <typename S, S (*get_sink)(void)>
    requires(IsSink<S&> && get_sink == nullptr)
struct GlobalSink<S, get_sink> {
    constinit static S inner_sink;
    using SinkImpl = Sink<S&>;

    static auto begin(const void* record, emt_size_t total_size, void*) -> void {
        SinkImpl& sink_impl = *new (sink_impl_slot.data()) SinkImpl{inner_sink, record, total_size};

        auto error = sink_impl.begin();
        if constexpr (!std::same_as<SinkError<S&>, Infallible>) {
            if (error.has_value()) {
                sink_impl.~SinkImpl();
                std::abort();
            }
        }
    }

    static auto out_ptr(const void* record, void (*)(const void*, emt_size_t, void*), void*)
        -> void {
        SinkImpl& sink_impl = *reinterpret_cast<SinkImpl*>(sink_impl_slot.data());

        auto error = SinkImpl::out_ptr(sink_impl, record);
        if constexpr (!std::same_as<SinkError<S&>, Infallible>) {
            if (error.has_value()) {
                sink_impl.~SinkImpl();
                std::abort();
            }
        }
    }

    static auto out(const void* data, emt_size_t size, void*) -> void {
        SinkImpl& sink_impl = *reinterpret_cast<SinkImpl*>(sink_impl_slot.data());

        auto error = sink_impl.out(data, size);
        if constexpr (!std::same_as<SinkError<S&>, Infallible>) {
            if (error.has_value()) {
                sink_impl.~SinkImpl();
                std::abort();
            }
        }
    }

    static auto finish(const void*, emt_size_t, void*) -> void {
        SinkImpl& sink_impl = *reinterpret_cast<SinkImpl*>(sink_impl_slot.data());

        auto error = std::move(sink_impl).finish();
        sink_impl.~SinkImpl(); // NOLINT(bugprone-use-after-move)
        if constexpr (!std::same_as<SinkError<S&>, Infallible>) {
            if (error.has_value()) {
                std::abort();
            }
        }
    }

private:
    alignas(SinkImpl) static EMT_THREAD_LOCAL
        constinit std::array<unsigned char, sizeof(SinkImpl)> sink_impl_slot;
};

struct MagicRecordConfig {
    unsigned char encoding = EMT_ENCODING_NONE;
    unsigned char ptr_width = static_cast<unsigned char>(Sink<StdoutSink&>::ptr_width);
    unsigned char alignment_power = Sink<StdoutSink&>::alignment_power;
    unsigned char ptr_encoding = EMT_DEFAULT_PTR_ENCODING;
    unsigned char flags = 0;
};

template <typename S = StdoutSink>
    requires(IsSink<S&>)
struct MagicConfig {
    using SinkType = S;

    S sink;

    [[nodiscard]]
    static constexpr auto get_factory() -> S (*)() {
        return nullptr;
    }
};

template <typename S>
    requires(IsSink<S>)
struct MagicConfigFactory {
    using SinkType = S;

    S (*sink)();

    [[nodiscard]]
    constexpr auto get_factory() const -> S (*)() {
        return sink;
    }
};

template <typename S>
    requires(IsSink<std::remove_cvref_t<S>&>)
constexpr auto make_magic_config(S&& sink) -> MagicConfig<std::remove_cvref_t<S>> {
    return {std::forward<S>(sink)};
}

template <typename S>
    requires(IsSink<S>)
constexpr auto make_magic_config(S (*sink)()) -> MagicConfigFactory<S> {
    return {sink};
}

template <typename F>
    requires(
        std::is_class_v<std::remove_cvref_t<F>> && !IsSink<std::remove_cvref_t<F>&> &&
        requires(F& fn) {
            { +fn } -> std::convertible_to<decltype(fn()) (*)()>;
        }
    )
constexpr auto make_magic_config(F&& fn) -> MagicConfigFactory<decltype(std::declval<F&>()())> {
    return {+std::forward<F>(fn)};
}

constexpr auto make_magic_config() -> MagicConfig<> { return {}; }

/// Builds the MGIC record. The config values are promises about how the trace
/// stream is encoded and how record pointers are serialized; creating the record
/// does not enforce them.
[[nodiscard]] constexpr auto make_magic_record(MagicRecordConfig config = {}) noexcept
    -> emt_magic_t {
    static_assert(sizeof(emt_magic_t) <= 0xFF);
    static_assert(offsetof(emt_magic_t, record_size) <= 0xFF);
    static_assert(offsetof(emt_magic_t, meta) <= 0xFF);
    static_assert(offsetof(emt_magic_t, endianness_probe) <= 0xFF);

    emt_magic_t record{};

    record.framing[0] = 'E';
    record.framing[1] = 'M';
    record.framing[2] = 'T';
    record.framing[3] = 10;
    record.framing[4] = static_cast<unsigned char>(offsetof(emt_magic_t, record_size));
    record.framing[5] = static_cast<unsigned char>(offsetof(emt_magic_t, meta));
    record.framing[6] = static_cast<unsigned char>(offsetof(emt_magic_t, endianness_probe));
    record.framing[7] = static_cast<unsigned char>(sizeof(emt_size_t));
    record.framing[8] = EMT_MAGIC_VERSION_MAJOR;
    record.framing[9] = EMT_MAGIC_VERSION_MINOR;
    record.framing[10] = 'M';
    record.framing[11] = 'G';
    record.framing[12] = 'I';
    record.framing[13] = 'C';

    record.record_size = sizeof(emt_magic_t);
    record.endianness_probe = EMT_ENDIANNESS_PROBE;

    constexpr std::array<unsigned char, 32> magic = {
        0xd1, 0x97, 0xf5, 0x22, 0xd9, 0x26, 0x9f, 0xd1, 0xad, 0x70, 0x33,
        0x92, 0xf6, 0x59, 0xdf, 0xd0, 0xfb, 0xec, 0xbd, 0x60, 0x97, 0x13,
        0x25, 0xe8, 0x92, 0x01, 0xb2, 0x5a, 0x38, 0x5d, 0x9e, 0xc7,
    };

    for (std::size_t i = 0; i < magic.size(); i++) {
        record.meta[i] = magic[i];
    }
    record.meta[32] = config.ptr_width;
    record.meta[33] = config.alignment_power;
    record.meta[34] = config.encoding;
    record.meta[35] = config.ptr_encoding;
    record.meta[36] = config.flags;

    return record;
}

namespace internal {

template <typename SinkImpl>
    requires requires {
        std::integral_constant<emt_size_t, SinkImpl::ptr_width>{};
        std::integral_constant<unsigned char, SinkImpl::alignment_power>{};
        std::integral_constant<unsigned char, SinkImpl::encoding_id>{};
        std::integral_constant<unsigned char, SinkImpl::ptr_encoding_id>{};
    }
[[nodiscard]] consteval auto make_magic_record_from_impl() noexcept -> emt_magic_t {
    return make_magic_record(
        MagicRecordConfig{
            .encoding = SinkImpl::encoding_id,
            .ptr_width = SinkImpl::ptr_width,
            .alignment_power = SinkImpl::alignment_power,
            .ptr_encoding = SinkImpl::ptr_encoding_id,
            .flags = sink_impl_has_packet_header<SinkImpl>() ? EMT_MAGIC_FLAG_PACKET_HEADER
                                                             : static_cast<unsigned char>(0),
        }
    );
}

} // namespace internal

template <typename S>
    requires(IsSink<S&>) && requires {
        std::integral_constant<emt_size_t, Sink<S&>::ptr_width>{};
        std::integral_constant<unsigned char, Sink<S&>::alignment_power>{};
        std::integral_constant<unsigned char, Sink<S&>::encoding_id>{};
        std::integral_constant<unsigned char, Sink<S&>::ptr_encoding_id>{};
    }
[[nodiscard]] consteval auto make_magic_record() noexcept -> emt_magic_t {
    return internal::make_magic_record_from_impl<Sink<S&>>();
}

static_assert(make_magic_record().record_size == sizeof(emt_magic_t));
static_assert(make_magic_record().framing[8] == EMT_MAGIC_VERSION_MAJOR);
static_assert(make_magic_record().meta[32] == EMT_DEFAULT_PTR_WIDTH);
static_assert(make_magic_record().meta[33] == EMT_DEFAULT_ALIGNMENT_POWER);
static_assert(make_magic_record().meta[34] == EMT_ENCODING_NONE);
static_assert(make_magic_record().meta[35] == EMT_DEFAULT_PTR_ENCODING);
static_assert(make_magic_record().meta[36] == 0);

#if defined(_WIN32) && !defined(EMT_NO_LIBC)
/// Switches stdout to binary mode so that the CRT does not translate `\n` into
/// `\r\n`. Only needed on Windows; there is no initialization frame.
inline void init_stdout_win() { _setmode(_fileno(stdout), _O_BINARY); }
#endif

#define EMT_CPP_TRACE_IMPL(fmt_info_attributes, postfix, fmt, ...)                                 \
    []<typename... Args>(const Args&... args) -> auto {                                            \
        using ::emt::StringLiteral;                                                                \
        constexpr ::emt_size_t formatter_id = ::emt::internal::get_formatter<Args...>();           \
        constexpr auto full_fmt_string = StringLiteral{fmt} + StringLiteral{postfix};              \
        static_assert(((::emt::internal::IsOpt<Args> || ::emt::Traceable<Args>) && ...));          \
        static_assert(::emt::internal::format_string_ok<full_fmt_string, Args...>(formatter_id));  \
        alignas(::emt::internal::get_alignment<Args...>())                                         \
            fmt_info_attributes static constexpr auto fmt_info =                                   \
                ::emt::internal::make_format_info<full_fmt_string, __FILE__, Args...>(             \
                    formatter_id, __LINE__                                                         \
                );                                                                                 \
        return ::emt::internal::emit_trace<::emt::internal::get_throw<Args...>()>(                 \
            &fmt_info, ::emt::internal::get_sink(args...), args...                                 \
        );                                                                                         \
    }(__VA_ARGS__)

#define EMT_CPP_TRACE(fmt_info_attributes, ...)                                                    \
    EMT_CPP_TRACE_IMPL(fmt_info_attributes, "", __VA_ARGS__)
#define EMT_CPP_TRACELN(fmt_info_attributes, ...)                                                  \
    EMT_CPP_TRACE_IMPL(fmt_info_attributes, "\n", __VA_ARGS__)

#ifdef EMT_DEFAULT_ATTR
#define MTRACE(...) EMT_CPP_TRACE(EMT_DEFAULT_SEC_ATTR, __VA_ARGS__)
#define MTRACELN(...) EMT_CPP_TRACELN(EMT_DEFAULT_SEC_ATTR, __VA_ARGS__)
#endif

#define EMT_CPP_GLOBAL_SINK_META(meta_attrs, ...)                                                                          \
    namespace emt::impl {                                                                                                  \
    constexpr auto cfg = ::emt::make_magic_config(__VA_ARGS__);                                                            \
    using CfgType = decltype(cfg);                                                                                         \
    using SinkType = CfgType::SinkType;                                                                                    \
    using GlobalSinkType = ::emt::GlobalSink<SinkType, cfg.get_factory()>;                                                 \
    using SinkImplType = GlobalSinkType::SinkImpl;                                                                         \
    static_assert(                                                                                                         \
        SinkImplType::ptr_encoding_id == ::emt::Sink<::emt::DefaultSink>::ptr_encoding_id,                                 \
        "the configured sink's pointer encoding must match EMT_DEFAULT_PTR_ENCODING"                                       \
    );                                                                                                                     \
    };                                                                                                                     \
    template <> /*NOLINTNEXTLINE(clang-diagnostic-unneeded-internal-declaration,bugprone-throwing-static-initialization)*/ \
    decltype(::emt::impl::GlobalSinkType::inner_sink)(::emt::impl::GlobalSinkType::inner_sink){                            \
        ::emt::impl::cfg.sink                                                                                              \
    };                                                                                                                     \
    template <>                                                                                                            \
    [[maybe_unused]] std::array<unsigned char, sizeof(::emt::impl::SinkImplType)>                                          \
        EMT_THREAD_LOCAL ::emt::impl::GlobalSinkType::sink_impl_slot{};                                                    \
    namespace emt::impl {                                                                                                  \
    using PhdrRecordHolder = ::emt::internal::PhdrRecord<SinkImplType, __FILE__, __LINE__>;                                \
    meta_attrs static auto emt_phdr_record = PhdrRecordHolder::make();                                                     \
    };                                                                                                                     \
                                                                                                                           \
    auto emt_default_begin(const void* info, emt_size_t total_size, void* extra_arg) -> void {                             \
        if constexpr (::emt::internal::sink_impl_has_packet_header<::emt::impl::SinkImplType>()) {                         \
            (void) &::emt::impl::emt_phdr_record;                                                                          \
        }                                                                                                                  \
        ::emt::impl::GlobalSinkType::begin(info, total_size, extra_arg);                                                   \
    }                                                                                                                      \
                                                                                                                           \
    auto emt_default_serialize_pointer(                                                                                    \
        const void* ptr, void (*out)(const void*, emt_size_t, void*), void* extra_arg                                      \
    ) -> void {                                                                                                            \
        ::emt::impl::GlobalSinkType::out_ptr(ptr, out, extra_arg);                                                         \
    }                                                                                                                      \
                                                                                                                           \
    auto emt_default_out(const void* data, emt_size_t size, void* extra_arg) -> void {                                     \
        ::emt::impl::GlobalSinkType::out(data, size, extra_arg);                                                           \
    }                                                                                                                      \
                                                                                                                           \
    auto emt_default_finish(const void* info, emt_size_t total_size, void* extra_arg) -> void {                            \
        ::emt::impl::GlobalSinkType::finish(info, total_size, extra_arg);                                                  \
    }

#define EMT_CPP_GLOBAL_SINK(...) EMT_CPP_GLOBAL_SINK_META(EMT_DEFAULT_META_SEC_ATTR, __VA_ARGS__)

// NOLINTBEGIN(clang-diagnostic-missing-designated-field-initializers)
#define EMT_CPP_MAGIC_META(attrs, meta_attrs, ...)                                                 \
    EMT_CPP_GLOBAL_SINK_META(meta_attrs, __VA_ARGS__)                                              \
    alignas(1 << ::emt::impl::SinkImplType::alignment_power)                                       \
        attrs emt_magic_t g_emt_default_magic =                                                    \
            ::emt::internal::make_magic_record_from_impl<::emt::impl::SinkImplType>()

#define EMT_CPP_MAGIC(attrs, ...) EMT_CPP_MAGIC_META(attrs, EMT_DEFAULT_META_SEC_ATTR, __VA_ARGS__)
// NOLINTEND(clang-diagnostic-missing-designated-field-initializers)

#define MTRACE_MAGIC(...) EMT_CPP_MAGIC(EMT_DEFAULT_SEC_ATTR, __VA_ARGS__)

} // namespace emt
// NOLINTEND(readability-named-parameter)

#endif // EMTRACE_EMTRACE_HPP
