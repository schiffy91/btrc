#include "AfAlgSHA256.h"
#if defined(__linux__) || defined(__ANDROID__)
#include <linux/if_alg.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

int btrcLinuxKernelSHA256(const unsigned char* data, size_t len, unsigned char out32[32]) {
	if (!out32) { return 0; }
	int sock = socket(AF_ALG, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
	if (sock < 0) { return 0; }
	struct sockaddr_alg sa;
	memset(&sa, 0, sizeof(sa));
	sa.salg_family = AF_ALG;
	memcpy(sa.salg_type, "hash", 5u);
	memcpy(sa.salg_name, "sha256", 7u);
	int ok = 0;
	if (bind(sock, (struct sockaddr*)&sa, sizeof(sa)) == 0) {
		int op = accept(sock, NULL, NULL);
		if (op >= 0) {
			size_t sent = 0;
			int writeOk = 1;
			while (sent < len) {
				ssize_t n = send(op, data + sent, len - sent, MSG_MORE);
				if (n <= 0) { writeOk = 0; break; }
				sent += (size_t)n;
			}
			if (writeOk) {
				if (len == 0) { (void)send(op, "", 0u, 0); }
				ssize_t got = recv(op, out32, 32u, 0);
				if (got == 32) { ok = 1; }
			}
			close(op);
		}
	}
	close(sock);
	return ok;
}
#else
int btrcLinuxKernelSHA256(const unsigned char* data, size_t len, unsigned char out32[32]) {
	(void)data; (void)len; (void)out32; return 0;
}
#endif
