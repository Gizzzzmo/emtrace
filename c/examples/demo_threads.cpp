#include "emtrace/emtrace.h"
#include <thread>

EMTRACE_MAGIC(3);

auto main() -> int {
    auto work = []() -> void {
        for (int i = 0; i < 1000000; i++) {
            EMTRACE("Just a string\n");
            EMTRACE_F(
                "Here are a few numbers: {} {} {} {}\n", VAL(int, 1), VAL(int, 2), VAL(int, 3),
                VAL(int, 4)
            );
        }
    };
#ifdef _WIN32
    emtrace_init_stdout_win();
#endif
    auto t1 = std::thread(work);
    auto t2 = std::thread(work);
    t1.join();
    t2.join();
    return 0;
}
