// Tests how pointers to records are serialized, the MGIC record, and the composition of sinks that
// change the encoding of the stream.
#include "cxx_test.hpp"
#include "test_bytes.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <emtrace/emtrace.hpp>
#include <optional>
#include <ostream>
#include <sstream>
#include <string>
#include <tuple>
#include <type_traits>
#include <utility>
#include <vector>

using cxxtest::Bytes;
using cxxtest::bytes_of;
using cxxtest::concat;
using cxxtest::payload;
using cxxtest::pointer_len;

namespace {

template <typename S>
auto serialize_pointer(S& sink, std::uintptr_t address) -> void {
    emt::Sink<S&> sink_impl{sink, nullptr, 0};
    (void) emt::Sink<S&>::out_ptr(sink_impl, reinterpret_cast<const void*>(address));
}

} // namespace

CXX_TEST(pointers_are_shifted_and_written_in_little_endian_order) {
    emt::ChangePtr<3, 8, Bytes, EMT_PTR_ENCODING_ABSOLUTE> sink{};
    serialize_pointer(sink, 0xABCDEF00U);

    CXX_CHECK_EQ(sink.inner, (Bytes{0xEF, 0xCD, 0xAB}));
}

CXX_TEST(change_ptr_selects_width_and_shift) {
    {
        emt::ChangePtr<2, 4, Bytes, EMT_PTR_ENCODING_ABSOLUTE> sink{};
        serialize_pointer(sink, 0x1234560U);
        CXX_CHECK_EQ(sink.inner, (Bytes{0x56, 0x34}));
    }
    {
        emt::ChangePtr<1, 0, Bytes, EMT_PTR_ENCODING_ABSOLUTE> sink{};
        serialize_pointer(sink, 0x1FFU);
        CXX_CHECK_EQ(sink.inner, (Bytes{0xFF}));
    }
    {
        emt::ChangePtr<3, 12, Bytes, EMT_PTR_ENCODING_ABSOLUTE> sink{};
        serialize_pointer(sink, 0x12345000U);
        CXX_CHECK_EQ(sink.inner, (Bytes{0x45, 0x23, 0x01}));
    }
    {
        // The value has to fit the platform's pointer width: on 32-bit targets only the low half
        // of the address is representable, and only that half is serialized.
        constexpr auto wide_address = static_cast<emt_ptr_t>(0x0102030405060708ULL);
        emt::ChangePtr<sizeof(emt_ptr_t), 0, Bytes, EMT_PTR_ENCODING_ABSOLUTE> sink{};
        serialize_pointer(sink, wide_address);
        CXX_CHECK_EQ(sink.inner, bytes_of(emt_ptr_t{wide_address}));
    }
}

CXX_TEST(change_ptr_exposes_its_dimensions) {
    using Sink3x10 = emt::Sink<emt::ChangePtr<3, 10, Bytes, EMT_PTR_ENCODING_ABSOLUTE>&>;
    static_assert(Sink3x10::ptr_width == 3);
    static_assert(Sink3x10::alignment_power == 10);
    static_assert(Sink3x10::encoding_id == EMT_ENCODING_NONE);
    static_assert(Sink3x10::ptr_encoding_id == EMT_PTR_ENCODING_ABSOLUTE);

    using SinkCobs = emt::Sink<emt::ChangePtr<2, 9, emt::Cobs<Bytes>>&>;
    static_assert(SinkCobs::ptr_width == 2);
    static_assert(SinkCobs::alignment_power == 9);
    static_assert(SinkCobs::encoding_id == EMT_ENCODING_COBS);
    static_assert(SinkCobs::ptr_encoding_id == EMT_DEFAULT_PTR_ENCODING);
}

CXX_TEST(default_vector_and_ostream_sinks_agree_on_the_pointer) {
    Bytes vector;
    serialize_pointer(vector, static_cast<std::uintptr_t>(0x123456700U));

    std::ostringstream stream;
    std::ostream& stream_ref = stream;
    {
        emt::Sink<std::ostream&> sink_impl{stream_ref, nullptr, 0};
        (void) emt::Sink<std::ostream&>::out_ptr(
            sink_impl, reinterpret_cast<const void*>(0x123456700U)
        );
        (void) std::move(sink_impl).finish();
    }
    const std::string written = stream.str();

    CXX_CHECK_EQ(Bytes(written.begin(), written.end()), vector);
    CXX_CHECK_EQ(pointer_len(vector), vector.size());
    CXX_CHECK_EQ(cxxtest::ptr_width, 3U);
}

CXX_TEST(change_ptr_defaults_to_a_mgic_delta_pointer) {
    emt::ChangePtr<3, 8, Bytes> sink{};
    serialize_pointer(sink, 0xABCDEF00U);

    const emt_ptr_t target = emt_ptr_t{0xABCDEF00U} >> 8;
    const emt_ptr_t base = reinterpret_cast<emt_ptr_t>(&::g_emt_default_magic) >> 8;
    const emt_ptr_t expected = target >= base ? (target - base) << 1 : (((base - target) << 1) - 1);

    Bytes expected_bytes;
    emt_ptr_t value = expected;
    do {
        auto byte = static_cast<unsigned char>(value & 0x7F);
        value >>= 7;
        if (value != 0) {
            byte |= 0x80;
        }
        expected_bytes.push_back(byte);
    } while (value != 0);

    CXX_CHECK_EQ(sink.inner, expected_bytes);
    static_assert(
        emt::Sink<emt::ChangePtr<3, 8, Bytes>&>::ptr_encoding_id == EMT_PTR_ENCODING_MGIC_DELTA
    );
}

CXX_TEST(cobs_sink_frames_the_whole_record) {
    emt::Cobs<Bytes> sink{};
    MTRACE("{}", 0, emt::opt_sink(sink));

    // The integer is made of four zeros, but the encoded record contains a single one: the
    // terminator. Pointer (1 byte) and integer (4 bytes) become 5 + 1 bytes, plus the terminator.
    CXX_CHECK_EQ(std::count(sink.inner.begin(), sink.inner.end(), 0), 1);
    CXX_CHECK_EQ(sink.inner.back(), 0);
    CXX_CHECK_EQ(sink.inner.size(), 8U);
}

CXX_TEST(magic_record_describes_the_stream) {
    const emt_magic_t record = emt::make_magic_record(
        emt::MagicRecordConfig{
            .encoding = EMT_ENCODING_COBS,
            .ptr_width = 2,
            .alignment_power = 11,
        }
    );

    CXX_CHECK_EQ(record.framing[0], 'E');
    CXX_CHECK_EQ(record.framing[1], 'M');
    CXX_CHECK_EQ(record.framing[2], 'T');
    CXX_CHECK_EQ(record.framing[10], 'M');
    CXX_CHECK_EQ(record.framing[11], 'G');
    CXX_CHECK_EQ(record.framing[12], 'I');
    CXX_CHECK_EQ(record.framing[13], 'C');
    CXX_CHECK_EQ(record.record_size, sizeof(emt_magic_t));
    CXX_CHECK_EQ(record.meta[32], 2);
    CXX_CHECK_EQ(record.meta[33], 11);
    CXX_CHECK_EQ(record.meta[34], EMT_ENCODING_COBS);
    CXX_CHECK_EQ(record.meta[35], EMT_DEFAULT_PTR_ENCODING);
}

CXX_TEST(magic_record_is_derived_from_the_sink) {
    {
        constexpr emt_magic_t record = emt::make_magic_record<emt::StdoutSink>();
        static_assert(record.meta[32] == EMT_DEFAULT_PTR_WIDTH);
        static_assert(record.meta[33] == EMT_DEFAULT_ALIGNMENT_POWER);
        static_assert(record.meta[34] == EMT_ENCODING_NONE);
        static_assert(record.meta[35] == EMT_DEFAULT_PTR_ENCODING);
    }
    {
        constexpr emt_magic_t record = emt::make_magic_record<emt::Cobs<>>();
        static_assert(record.meta[32] == EMT_DEFAULT_PTR_WIDTH);
        static_assert(record.meta[34] == EMT_ENCODING_COBS);
        static_assert(record.meta[35] == EMT_DEFAULT_PTR_ENCODING);
    }
    {
        constexpr emt_magic_t record =
            emt::make_magic_record<emt::ChangePtr<2, 10, emt::Cobs<>, EMT_PTR_ENCODING_ABSOLUTE>>();
        static_assert(record.meta[32] == 2);
        static_assert(record.meta[33] == 10);
        static_assert(record.meta[34] == EMT_ENCODING_COBS);
        static_assert(record.meta[35] == EMT_PTR_ENCODING_ABSOLUTE);
    }
    {
        constexpr emt_magic_t record = emt::make_magic_record<
            emt::ChangePtr<3, 10, emt::Cobs<>, EMT_PTR_ENCODING_MGIC_DELTA>>();
        static_assert(record.meta[35] == EMT_PTR_ENCODING_MGIC_DELTA);
    }
}

CXX_TEST(magic_records_share_the_constant_that_identifies_them) {
    const emt_magic_t a = emt::make_magic_record();
    const emt_magic_t b =
        emt::make_magic_record(emt::MagicRecordConfig{.encoding = EMT_ENCODING_COBS});

    CXX_CHECK_EQ(Bytes(a.meta, a.meta + 32), Bytes(b.meta, b.meta + 32));
    CXX_CHECK_EQ(a.framing[8], 3);
    CXX_CHECK_EQ(a.meta[36], 0);
}

namespace {

template <typename S>
concept CanWrapInCobs = requires { typename emt::Cobs<S>; };

struct FailingOutSink {
    std::size_t limit = 0;
    Bytes written;
    int finishes = 0;
};

} // namespace

template <>
struct emt::Sink<FailingOutSink&> {
    using Error = int;
    static constexpr unsigned char encoding_id = EMT_ENCODING_NONE;
    static constexpr emt_size_t ptr_width = EMT_DEFAULT_PTR_WIDTH;
    static constexpr unsigned char alignment_power = EMT_DEFAULT_ALIGNMENT_POWER;
    static constexpr unsigned char ptr_encoding_id = EMT_DEFAULT_PTR_ENCODING;

    Sink(FailingOutSink& s, const void* /*record*/, emt_size_t /*total_size*/) : sink(s) {}

    static auto begin() -> std::optional<Error> { return std::nullopt; }

    template <typename SI>
    static auto out_ptr(SI&& sink_impl, const void* record)
        -> std::optional<typename std::remove_reference_t<SI>::Error> {
        return internal::out_pointer<ptr_encoding_id>(
            std::forward<SI>(sink_impl), record, &::g_emt_default_magic, ptr_width, alignment_power
        );
    }

    auto out(const void* data, emt_size_t size) -> std::optional<Error> {
        if (sink.written.size() + size > sink.limit) {
            return 42;
        }
        const auto* bytes = static_cast<const unsigned char*>(data);
        sink.written.insert(sink.written.end(), bytes, bytes + size);
        return std::nullopt;
    }

    auto finish() -> std::optional<Error> {
        sink.finishes++;
        return std::nullopt;
    }

private:
    FailingOutSink& sink;
};

CXX_TEST(packet_header_magic_flags_and_cobs_ordering_constraints) {
    auto seq_provider = []() -> std::uint32_t { return 0; };
    using HdrStdout = decltype(emt::with_header<"[{}] ">(seq_provider));
    using HdrCobs = decltype(emt::with_header<"[{}] ">(seq_provider, emt::Cobs<>{}));
    using HdrChanged =
        decltype(emt::with_header<"[{}] ">(seq_provider, emt::ChangePtr<2, 10, emt::Cobs<>>{}));

    static_assert(emt::IsSink<HdrStdout&>);
    static_assert(emt::IsSink<HdrCobs&>);
    static_assert(emt::IsSink<HdrChanged&>);
    static_assert(!CanWrapInCobs<HdrStdout>);

    constexpr emt_magic_t plain_hdr = emt::make_magic_record<HdrStdout>();
    static_assert(plain_hdr.framing[8] == 3);
    static_assert(plain_hdr.meta[34] == EMT_ENCODING_NONE);
    static_assert(plain_hdr.meta[36] == EMT_MAGIC_FLAG_PACKET_HEADER);

    constexpr emt_magic_t cobs_hdr = emt::make_magic_record<HdrCobs>();
    static_assert(cobs_hdr.meta[34] == EMT_ENCODING_COBS);
    static_assert(cobs_hdr.meta[36] == EMT_MAGIC_FLAG_PACKET_HEADER);

    constexpr emt_magic_t changed_hdr = emt::make_magic_record<HdrChanged>();
    static_assert(changed_hdr.meta[32] == 2);
    static_assert(changed_hdr.meta[33] == 10);
    static_assert(changed_hdr.meta[34] == EMT_ENCODING_COBS);
    static_assert(changed_hdr.meta[36] == EMT_MAGIC_FLAG_PACKET_HEADER);

    constexpr auto phdr_record =
        emt::Sink<HdrStdout&>::template make_header_record<"hdr_test.cpp">(123);
    static_assert(phdr_record.frameing[0] == 'E');
    static_assert(phdr_record.frameing[1] == 'M');
    static_assert(phdr_record.frameing[2] == 'T');
    static_assert(phdr_record.frameing[8] == EMT_PACKET_HEADER_VERSION_MAJOR);
    static_assert(phdr_record.frameing[9] == EMT_PACKET_HEADER_VERSION_MINOR);
    static_assert(phdr_record.frameing[10] == 'P');
    static_assert(phdr_record.frameing[11] == 'H');
    static_assert(phdr_record.frameing[12] == 'D');
    static_assert(phdr_record.frameing[13] == 'R');
    static_assert(phdr_record.layout[2] == 1); // 1 header arg
    CXX_CHECK_EQ(std::string(phdr_record.format), "[{}] ");
    CXX_CHECK_EQ(std::string(phdr_record.file), "hdr_test.cpp");
}

CXX_TEST(packet_header_emits_header_before_pointer_and_trace_args) {
    Bytes buf;
    std::uint32_t seq = 10;
    auto sink = emt::with_header<"[{} {}] ">(
        [&]() -> std::tuple<std::uint32_t, const char*> { return {seq++, "hi"}; }, buf
    );

    MTRACE("val={}", std::int32_t{-7}, emt::opt_sink(sink));

    // Layout: [uint32_t 10] ["hi\0"] [delta ptr (varint)] [int32_t -7]
    const Bytes expected_prefix = concat(bytes_of(std::uint32_t{10}), Bytes{'h', 'i', 0});
    CXX_CHECK_EQ(
        Bytes(buf.begin(), buf.begin() + static_cast<std::ptrdiff_t>(expected_prefix.size())),
        expected_prefix
    );
    const Bytes tail(buf.begin() + static_cast<std::ptrdiff_t>(expected_prefix.size()), buf.end());
    CXX_CHECK_EQ(payload(tail), bytes_of(std::int32_t{-7}));
    CXX_CHECK_EQ(seq, 11U);
}

CXX_TEST(packet_header_zero_args_and_cobs_wrapping) {
    {
        Bytes buf;
        auto sink = emt::with_header<"[STATIC] ">(buf);
        MTRACE("{}", std::int32_t{55}, emt::opt_sink(sink));
        CXX_CHECK_EQ(payload(buf), bytes_of(std::int32_t{55}));
    }
    {
        emt::Cobs<Bytes> cobs_sink{};
        auto sink = emt::with_header<"[{}] ">(
            [n = std::uint32_t{0}]() mutable -> std::uint32_t { return n++; }, cobs_sink
        );
        MTRACE("{}", std::int32_t{0}, emt::opt_sink(sink));
        // Header (4 zero bytes) + pointer + int32 (4 zero bytes) must be COBS-encoded into a
        // single frame ending with one zero terminator.
        CXX_CHECK_EQ(std::count(cobs_sink.inner.begin(), cobs_sink.inner.end(), 0), 1);
        CXX_CHECK_EQ(cobs_sink.inner.back(), 0);
    }
}

CXX_TEST(packet_header_propagates_inner_sink_errors) {
    FailingOutSink inner{
        .limit = 2, .written = {}, .finishes = 0
    }; // too small for a 4-byte uint32_t header
    auto sink = emt::with_header<"[{}] ">([]() -> std::uint32_t { return 1; }, inner);
    const std::optional<int> err = MTRACE("{}", std::int32_t{99}, emt::opt_sink(sink));
    CXX_CHECK(err.has_value());
    CXX_CHECK_EQ(err.value_or(-1), 42);
    CXX_CHECK_EQ(inner.finishes, 0);
}
