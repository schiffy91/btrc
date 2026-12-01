#ifndef BTRC_STDLIB_IPC_WINDOWS_PEER_CREDENTIALS_H
#define BTRC_STDLIB_IPC_WINDOWS_PEER_CREDENTIALS_H

unsigned int btrcIpcNamedPipeClientSid(unsigned long long pipe, char *text, unsigned int capacity);

unsigned long long btrcIpcCurrentUser(void);
#endif
