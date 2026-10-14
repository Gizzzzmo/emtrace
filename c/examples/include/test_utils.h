#ifndef TEST_UTILS_H
#define TEST_UTILS_H

#if defined(__GNUC__) || defined(__clang__)

#ifdef __APPLE__
#define TEST_EXPECTED_SECTION __attribute__((section(".emt_exp,.emt_exp"), used))
#else
#define TEST_EXPECTED_SECTION __attribute__((section(".emt_exp"), used))
#endif // __APPLE__

#elif defined(_MSC_VER)
// MSVC refuses __declspec(allocate) for a section that hasn't been declared beforehand.
#pragma section(".emt_exp", read)
#define TEST_EXPECTED_SECTION __declspec(allocate(".emt_exp"))
#else
#define TEST_EXPECTED_SECTION
#endif

#define EXPECT_OUTPUT(exp)                                                                         \
    extern char expected[];                                                                        \
    TEST_EXPECTED_SECTION char expected[] = exp

#ifdef TEST_COBS
#define CPP_TEST_SINK                                                                              \
    emt::Cobs {}
#define CPP_TEST_SINK_ALIGNED(ptr_width, alignment_power)                                          \
    emt::ChangePtr<(ptr_width), (alignment_power), emt::Cobs<>> {}
#else
#define CPP_TEST_SINK
#define CPP_TEST_SINK_ALIGNED(ptr_width, alignment_power)                                          \
    emt::ChangePtr<(ptr_width), (alignment_power)> {}
#endif

#endif // TEST_UTILS_H
