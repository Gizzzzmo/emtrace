#include "test_utils.h"
#include <emtrace/emtrace.hpp>
#include <iostream>
#include <vector>

// MTRACE_MAGIC takes the sink that is used by every MTRACE call without emt::opt_sink. A sink
// passed by value, like the vector here, is stored in a global variable, which is accessible via
// emt::GlobalSink<SinkType>::inner_sink.
//
// Records using the global sink are collected; nothing reaches stdout until we write out what has
// been collected.

EXPECT_OUTPUT(
    "collected 1\n"
    "collected 2\n"
    "sent directly to stdout 3\n"
);

using Capture = std::vector<unsigned char>;

// The sink passed by value is stored in a global variable. It has to be constant initializable,
// which is the case for an empty std::vector - except with MSVC's debug CRT, whose debug iterator
// proxies allocate during constant evaluation. There the factory form is used instead.
#if defined(_MSC_VER) && defined(_ITERATOR_DEBUG_LEVEL) && _ITERATOR_DEBUG_LEVEL > 0
namespace {

auto capture_instance() -> Capture& {
    static Capture instance;
    return instance;
}

} // namespace
MTRACE_MAGIC(capture_instance);
#else
MTRACE_MAGIC(Capture{});
#endif

auto main() -> int {
#ifdef _WIN32
    emt::init_stdout_win();
#endif

    MTRACELN("collected {}", 1);
    MTRACELN("collected {}", 2);

#if defined(_MSC_VER) && defined(_ITERATOR_DEBUG_LEVEL) && _ITERATOR_DEBUG_LEVEL > 0
    const Capture& capture = capture_instance();
#else
    const Capture& capture = emt::GlobalSink<Capture>::inner_sink;
#endif
    std::cout.write(
        reinterpret_cast<const char*>(capture.data()), static_cast<std::streamsize>(capture.size())
    );

    // emt::opt_sink still overrides the global sink for a single call
    MTRACELN("sent directly to stdout {}", 3, emt::opt_sink(std::cout));

    return 0;
}
