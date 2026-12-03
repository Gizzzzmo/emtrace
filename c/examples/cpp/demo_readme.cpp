#include <emtrace/emtrace.hpp>

MTRACE_MAGIC();

auto main() -> int {
#ifdef _WIN32
    emt::init_stdout_win();
#endif
    MTRACELN("Hello World!");

    int a = 1;
    int b = 2;
    MTRACELN("{} + {} = {}", a, b, a + b);
}
