#include <emtrace/emtrace.h>

EMTRACE_MAGIC(3);

int main(void) {
#ifdef _WIN32
    emtrace_init_stdout_win();
#endif
    EMTRACELN("Hello World!");

    int a = 1;
    int b = 2;
    EMTRACELN_F("{} + {} = {}", VAL(int, a), VAL(int, b), VAL(int, a + b));
}
