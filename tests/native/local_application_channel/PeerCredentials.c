/* Run on the target against its connected IPC primitive. */
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <sddl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "../../../src/stdlib/Net/IPC/Windows/PeerCredentials.h"
int main(void) {
    char path[96], sid[192], byte = 'x';
    DWORD n; HANDLE token;
    snprintf(path, sizeof path, "\\\\.\\pipe\\btrc-peer-%lu", (unsigned long)GetCurrentProcessId());
    HANDLE server = CreateNamedPipeA(path, PIPE_ACCESS_DUPLEX | FILE_FLAG_FIRST_PIPE_INSTANCE,
        PIPE_TYPE_BYTE | PIPE_REJECT_REMOTE_CLIENTS, 1, 64, 64, 0, NULL);
    if (server == INVALID_HANDLE_VALUE) return 1;
    HANDLE client = CreateFileA(path, GENERIC_READ | GENERIC_WRITE, 0, NULL, OPEN_EXISTING, 0, NULL);
    if (client == INVALID_HANDLE_VALUE || (!ConnectNamedPipe(server, NULL) && GetLastError() != ERROR_PIPE_CONNECTED)) return 2;
    if (!WriteFile(client, &byte, 1, &n, NULL) || !ReadFile(server, &byte, 1, &n, NULL)) return 3;
    if (btrcIpcNamedPipeClientSid((uintptr_t)server, sid, sizeof sid)) return 4;
    if (!OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &token)) return 5;
    union { TOKEN_USER aligned; unsigned char data[sizeof(TOKEN_USER)+SECURITY_MAX_SID_SIZE]; } user;
    if (!GetTokenInformation(token, TokenUser, &user, sizeof user, &n)) return 6;
    PSID actual;
    if (!ConvertStringSidToSidA(sid, &actual) || !EqualSid(user.aligned.User.Sid, actual)) return 7;
    LocalFree(actual);
    if (btrcIpcNamedPipeClientSid((uintptr_t)client, sid, sizeof sid) == ERROR_SUCCESS) return 8;
    if (btrcIpcNamedPipeClientSid((uintptr_t)server, sid, 1) != ERROR_INSUFFICIENT_BUFFER) return 9;
    CloseHandle(token); CloseHandle(client); CloseHandle(server);
    return 0;
}
#else
#include <unistd.h>
#include "../../../src/stdlib/Net/IPC/LinuxKernel/PeerCredentials.h"
int main(void) {
    int pair[2];
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, pair) != 0) return 1;
    unsigned long long user = ~0ULL;
    int valid = btrcIpcPeerUser(pair[0], &user) == 0 && user == (unsigned long long)geteuid();
    close(pair[0]); close(pair[1]);
    return !valid || btrcIpcPeerUser(-1, &user) == 0;
}
#endif
