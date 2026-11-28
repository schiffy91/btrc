#include "PeerCredentials.h"
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <sddl.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

unsigned int btrcIpcNamedPipeClientSid(unsigned long long pipe, char *text, unsigned int capacity) {
    HANDLE handle = (HANDLE)(uintptr_t)pipe;
    HANDLE previous = NULL, client = NULL;
    ULONG process;
    DWORD status = ERROR_SUCCESS, required = 0;
    if (!text || !capacity) return ERROR_INVALID_PARAMETER;
    if (!GetNamedPipeClientProcessId(handle, &process)) return GetLastError();
    /* Identify the message's security context even when the client used an
     * impersonation token. A process lookup by PID can race with PID reuse. */
    if (!OpenThreadToken(GetCurrentThread(), TOKEN_QUERY | TOKEN_IMPERSONATE, TRUE, &previous)) {
        status = GetLastError();
        if (status != ERROR_NO_TOKEN) return status;
    }
    if (!ImpersonateNamedPipeClient(handle)) {
        status = GetLastError();
        if (previous) CloseHandle(previous);
        return status;
    }
    status = OpenThreadToken(GetCurrentThread(), TOKEN_QUERY, TRUE, &client) ? ERROR_SUCCESS : GetLastError();
    if (!(previous ? SetThreadToken(NULL, previous) : RevertToSelf())) {
        /* Returning would run the caller as another user. */
        abort();
    }
    if (previous) CloseHandle(previous);
    if (status != ERROR_SUCCESS) return status;

    GetTokenInformation(client, TokenUser, NULL, 0, &required);
    status = GetLastError();
    if (status == ERROR_INSUFFICIENT_BUFFER) {
        TOKEN_USER *user = malloc(required);
        if (!user) status = ERROR_OUTOFMEMORY;
        else {
            char *sid = NULL;
            if (!GetTokenInformation(client, TokenUser, user, required, &required) ||
                !ConvertSidToStringSidA(user->User.Sid, &sid)) status = GetLastError();
            else {
                size_t size = strlen(sid) + 1;
                status = size <= capacity ? ERROR_SUCCESS : ERROR_INSUFFICIENT_BUFFER;
                if (status == ERROR_SUCCESS) memcpy(text, sid, size);
                LocalFree(sid);
            }
            free(user);
        }
    }
    CloseHandle(client);
    return status;
}
