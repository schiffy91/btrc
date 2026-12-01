#pragma once

#include <linux/if_alg.h>
#include <stdint.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#ifndef AF_ALG
#define AF_ALG 38
#endif
#ifndef MSG_MORE
#define MSG_MORE 0x8000
#endif

typedef struct BtrcAfAlgSHA256State {
	int tfmFd;
	int opFd;
} *BtrcAfAlgSHA256Handle;

static inline BtrcAfAlgSHA256Handle btrcAfAlgSHA256Create(void) {
	int tfm = socket(AF_ALG, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
	if (tfm < 0) { tfm = socket(AF_ALG, SOCK_SEQPACKET, 0); }
	if (tfm < 0) { return NULL; }
	struct sockaddr_alg sa;
	memset(&sa, 0, sizeof(sa));
	sa.salg_family = AF_ALG;
	memcpy(sa.salg_type, "hash", 5);
	memcpy(sa.salg_name, "sha256", 7);
	if (bind(tfm, (const struct sockaddr*)&sa, (socklen_t)sizeof(sa)) < 0) {
		close(tfm);
		return NULL;
	}
	int op = accept(tfm, NULL, NULL);
	if (op < 0) {
		close(tfm);
		return NULL;
	}
	BtrcAfAlgSHA256Handle handle = (BtrcAfAlgSHA256Handle)calloc(1, sizeof(*handle));
	if (handle == NULL) {
		close(op);
		close(tfm);
		return NULL;
	}
	handle->tfmFd = tfm;
	handle->opFd = op;
	return handle;
}

static inline int btrcAfAlgSHA256Update(BtrcAfAlgSHA256Handle handle, const unsigned char* data, int length) {
	if (handle == NULL) { return 0; }
	if (data == NULL || length <= 0) { return 1; }
	int offset = 0;
	while (offset < length) {
		ssize_t sent = send(handle->opFd, data + offset, (size_t)(length - offset), MSG_MORE);
		if (sent <= 0) { return 0; }
		offset += (int)sent;
	}
	return 1;
}

static inline int btrcAfAlgSHA256Finish(BtrcAfAlgSHA256Handle handle, unsigned char* output) {
	if (handle == NULL || output == NULL) { return 0; }
	ssize_t got = recv(handle->opFd, output, 32, 0);
	return got == 32 ? 1 : 0;
}

static inline void btrcAfAlgSHA256Destroy(BtrcAfAlgSHA256Handle handle) {
	if (handle == NULL) { return; }
	if (handle->opFd >= 0) { close(handle->opFd); }
	if (handle->tfmFd >= 0) { close(handle->tfmFd); }
	free(handle);
}
