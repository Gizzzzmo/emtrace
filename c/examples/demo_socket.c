#include "emtrace/emtrace.h"

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <netinet/in.h>
#include <sys/socket.h>
#include <unistd.h> // read(), write(), close()

#define MAX 80
#define PORT 8080
#define SA struct sockaddr

static void out(const void* data, size_t size, int connfd) { (void) write(connfd, data, size); }
static void out_void(const void* data, size_t size, void* extra_arg) {
    out(data, size, (int) (intptr_t) extra_arg);
}
static void begin(const void* info, size_t total_size, int connfd) {
    (void) info;
    (void) total_size;
    (void) connfd;
}
#define SERIALIZE_POINTER(ptr, out_fn, connfd)                                                     \
    emt_out_pointer(                                                                               \
        ptr, &magic, sizeof(emt_ptr_t), 0, EMT_PTR_ENCODING_MGIC_DELTA, out_void,                   \
        (void*) (intptr_t) (connfd)                                                                 \
    );

#define DUMMY(x, y, z) ((void) 0)

#define TRACE(connfd, str)                                                                         \
    EMT_TRACE(                                                                                     \
        __attribute__((used)) __attribute__((section(".emtrace"))) const, EMT_NO_FORMAT, out,      \
        SERIALIZE_POINTER, begin, DUMMY, connfd, "", str                                           \
    )

#define TRACEF(connfd, fmt, ...)                                                                   \
    EMT_TRACE_F_FORWARD(                                                                           \
        __attribute__((used)) __attribute__((section(".emtrace"))) const, EMT_PY_FORMAT, out,      \
        SERIALIZE_POINTER, begin, DUMMY, connfd, "", fmt, EMT_ARG_##__VA_ARGS__, EMT_END           \
    )

int main(void) {
    int sockfd;
    socklen_t len;
    struct sockaddr_in servaddr;
    struct sockaddr_in cli;

    // socket create and verification
    sockfd = socket(AF_INET, SOCK_STREAM, 0);
    if (sockfd == -1) {
        printf("socket creation failed...\n");
        exit(0);
    } else {
        printf("Socket successfully created..\n");
    }
    memset(&servaddr, 0, sizeof(servaddr));

    servaddr.sin_family = AF_INET;
    servaddr.sin_addr.s_addr = htonl(INADDR_ANY);
    servaddr.sin_port = htons(PORT);

    if ((bind(sockfd, (SA*) &servaddr, sizeof(servaddr))) != 0) {
        printf("socket bind failed...\n");
        exit(0);
    } else {
        printf("Socket successfully binded..\n");
    }

    if ((listen(sockfd, 5)) != 0) {
        printf("Listen failed...\n");
        exit(0);
    } else {
        printf("Server listening..\n");
    }
    len = sizeof(cli);

    while (true) {
        int connfd = accept(sockfd, (SA*) &cli, &len);
        if (connfd < 0) {
            printf("server accept failed...\n");
            exit(0);
        } else {
            printf("server accept the client...\n");
        }

        EMT_DEFAULT_SEC_ATTR static emt_magic_t magic = EMT_MAGIC(
            EMT_ENCODING_NONE, sizeof(emt_ptr_t), 0, EMT_PTR_ENCODING_MGIC_DELTA
        );

        int x = 1;
        int y = 2;
        for (int i = 0; i < 15; i++) {
            TRACEF(connfd, "Hello, World! {:d}", VAL(int, y));
            TRACE(connfd, "  test\n");
            TRACEF(
                connfd, "Hello, World! 0x{0:x} {2:d} {1:d}\n", //
                VAL(int, i), VAL(int, 'a'), VAL(void*, &x)
            );
            TRACEF(connfd, "{:-^20d}\n", VAL(int, i));
            for (int j = i; j > 3; j--) {
                TRACEF(connfd, "|{:^18d}|\n", VAL(int, j));
            }
            TRACE(
                connfd, "--------------------\n"
                        "|                  |\n"
                        "--------------------\n"
            );
        }

        TRACE(connfd, "Hello World!\n");
        close(connfd);
    }

    // After chatting close the socket
    close(sockfd);
}
