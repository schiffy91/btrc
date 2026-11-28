#include "../../../src/stdlib/Hardware/Bluetooth/Linux/LowEnergy.c"
#include <assert.h>

int main(void) {
    int pair[2];
    assert(socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_NONBLOCK, 0, pair) == 0);
    long long endpoint = take(pair[0]);
    assert(endpoint >= 0);
    assert(send(pair[1], "abcdef", 6, 0) == 6);
    unsigned char bytes[4];
    assert(btrcLERead(endpoint, bytes, 2, 0) == 2 && !memcmp(bytes, "ab", 2));
    assert(btrcLERead(endpoint, bytes, 4, 0) == 4 && !memcmp(bytes, "cdef", 4));
    assert(btrcLERead(endpoint, bytes, 1, 0) == -1);
    close(pair[1]);
    assert(btrcLERead(endpoint, bytes, 1, 100) == 0);
    btrcLEClose(endpoint);
    return 0;
}
