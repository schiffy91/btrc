#ifndef BTRC_STDLIB_NETWORK_SOCKETS_H
#define BTRC_STDLIB_NETWORK_SOCKETS_H

/* SDK includes and C11 helpers for BSD-socket operations in Net.Sockets. */
#include <arpa/inet.h>
#include <errno.h>
#include <limits.h>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <stdint.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <unistd.h>

static inline int btrcSocketKeepAliveTiming(int descriptor, int idleSeconds, int intervalSeconds, int probes) {
#if defined(TCP_KEEPIDLE)
	int idle = TCP_KEEPIDLE;
#else
	int idle = TCP_KEEPALIVE;
#endif
	if (setsockopt(descriptor, IPPROTO_TCP, idle, &idleSeconds, sizeof(idleSeconds)) != 0) { return -1; }
	if (setsockopt(descriptor, IPPROTO_TCP, TCP_KEEPINTVL, &intervalSeconds, sizeof(intervalSeconds)) != 0) { return -1; }
	return setsockopt(descriptor, IPPROTO_TCP, TCP_KEEPCNT, &probes, sizeof(probes));
}

static inline int btrcSocketUnacknowledgedTimeout(int descriptor, int milliseconds) {
#if defined(TCP_USER_TIMEOUT)
	unsigned int limit = (unsigned int)milliseconds;
	return setsockopt(descriptor, IPPROTO_TCP, TCP_USER_TIMEOUT, &limit, sizeof(limit));
#elif defined(TCP_RXT_CONNDROPTIME)
	int seconds = (milliseconds + 999) / 1000;
	return setsockopt(descriptor, IPPROTO_TCP, TCP_RXT_CONNDROPTIME, &seconds, sizeof(seconds));
#else
	(void)descriptor;
	(void)milliseconds;
	return -1;
#endif
}

static inline int btrcUnixSocketOpen(void) {
	return socket(AF_INET, SOCK_STREAM, 0);
}

static inline int btrcUnixSocketBindAndListen(int descriptor, long long addressHostOrder, int port, int backlog) {
	int yes = 1;
	struct sockaddr_in local;
	memset(&local, 0, sizeof(local));
	local.sin_family = AF_INET;
	local.sin_port = htons((unsigned short)port);
	local.sin_addr.s_addr = htonl((uint32_t)(addressHostOrder & 0xFFFFFFFFLL));
	if (setsockopt(descriptor, SOL_SOCKET, SO_REUSEADDR, &yes, sizeof(yes)) != 0) { return -1; }
	if (bind(descriptor, (struct sockaddr*)&local, sizeof(local)) != 0) { return -1; }
	return listen(descriptor, backlog);
}

static inline int btrcUnixSocketLocalPort(int descriptor) {
	struct sockaddr_in local;
	memset(&local, 0, sizeof(local));
	socklen_t length = sizeof(local);
	if (getsockname(descriptor, (struct sockaddr*)&local, &length) != 0) { return -1; }
	return (int)ntohs(local.sin_port);
}

static inline int btrcUnixSocketAccept(int descriptor, long long* peerHostOrder) {
	struct sockaddr_in remote;
	memset(&remote, 0, sizeof(remote));
	socklen_t length = sizeof(remote);
	int accepted = accept(descriptor, (struct sockaddr*)&remote, &length);
	if (accepted >= 0 && peerHostOrder != NULL) {
		*peerHostOrder = (long long)(uint32_t)ntohl(remote.sin_addr.s_addr);
	}
	return accepted;
}

static inline int btrcUnixSocketConnectStart(int descriptor, long long addressHostOrder, int port, int* failure) {
	struct sockaddr_in target;
	memset(&target, 0, sizeof(target));
	target.sin_family = AF_INET;
	target.sin_port = htons((unsigned short)port);
	target.sin_addr.s_addr = htonl((uint32_t)(addressHostOrder & 0xFFFFFFFFLL));
	if (connect(descriptor, (struct sockaddr*)&target, sizeof(target)) == 0) {
		*failure = 0;
		return 0;
	}
	int err = errno;
	*failure = err;
	if (err == EINPROGRESS || err == EINTR) { return 1; }
	return -1;
}

static inline int btrcUnixSocketFinishError(int descriptor) {
	int failure = 0;
	socklen_t length = sizeof(failure);
	if (getsockopt(descriptor, SOL_SOCKET, SO_ERROR, &failure, &length) != 0) { return errno; }
	return failure;
}

static inline int btrcUnixSocketResolveIPv4(const char* host, long long* addressHostOrder) {
	if (host == NULL || host[0] == '\0' || addressHostOrder == NULL) { return -1; }
	struct addrinfo hints;
	memset(&hints, 0, sizeof(hints));
	hints.ai_family = AF_INET;
	hints.ai_socktype = SOCK_STREAM;
	struct addrinfo* found = NULL;
	if (getaddrinfo(host, NULL, &hints, &found) != 0 || found == NULL) { return -1; }
	long long number = -1LL;
	if ((int)found->ai_family == (int)AF_INET && found->ai_addr != NULL) {
		struct sockaddr_in* address = (struct sockaddr_in*)found->ai_addr;
		number = (long long)(uint32_t)ntohl(address->sin_addr.s_addr);
	}
	freeaddrinfo(found);
	if (number < 0LL) { return -1; }
	*addressHostOrder = number;
	return 0;
}

static inline int btrcUnixSocketPair(int* firstDescriptor, int* secondDescriptor) {
	int pair[2];
	if (socketpair(AF_UNIX, SOCK_STREAM, 0, pair) != 0) { return -1; }
	*firstDescriptor = pair[0];
	*secondDescriptor = pair[1];
	return 0;
}

static inline int btrcUnixSocketPollOne(int descriptor, int events, int timeoutMilliseconds) {
	struct pollfd pending;
	pending.fd = descriptor;
	pending.events = (short)events;
	pending.revents = 0;
	int ready = poll(&pending, (nfds_t)1, timeoutMilliseconds);
	if (ready < 0 && errno == EINTR) { return -2; }
	return ready;
}

static inline int btrcUnixSocketPollMany(const int* descriptors, const int* events, int count, int timeoutMilliseconds) {
	struct pollfd slots[64];
	int bounded = count < 64 ? count : 64;
	for (int index = 0; index < bounded; index++) {
		slots[index].fd = descriptors[index];
		slots[index].events = (short)events[index];
		slots[index].revents = 0;
	}
	int ready = poll(slots, (nfds_t)bounded, timeoutMilliseconds);
	if (ready < 0 && errno == EINTR) { return 0; }
	return ready;
}

static inline int btrcUnixSocketSetBoolOption(int descriptor, int isTcpLevel, int isNoDelay, int enabled) {
	int level = isTcpLevel ? IPPROTO_TCP : SOL_SOCKET;
	int name = isNoDelay ? TCP_NODELAY : SO_KEEPALIVE;
	int value = enabled ? 1 : 0;
	return setsockopt(descriptor, level, name, &value, sizeof(value)) == 0 ? 0 : -1;
}

static inline int btrcUnixSocketRecv(int descriptor, unsigned char* buffer, int capacity, int* outErrno) {
	ssize_t count = recv(descriptor, buffer, (size_t)capacity, 0);
	if (count >= (ssize_t)0) { return (int)count; }
	*outErrno = errno;
	return -1;
}

static inline int btrcUnixSocketSend(int descriptor, const unsigned char* data, int length, int* outErrno) {
	ssize_t count = send(descriptor, data, (size_t)length, MSG_NOSIGNAL);
	if (count >= (ssize_t)0) { return (int)count; }
	*outErrno = errno;
	return -1;
}

static inline int btrcUnixSocketShutdownSend(int descriptor) {
	return shutdown(descriptor, SHUT_WR) == 0 ? 0 : -1;
}

static inline void btrcUnixSocketShutdownBoth(int descriptor) {
	if (descriptor >= 0) { shutdown(descriptor, SHUT_RDWR); }
}

static inline void btrcUnixSocketClose(int descriptor) {
	if (descriptor >= 0) { close(descriptor); }
}

static inline int btrcUnixSocketLastErrno(void) { return errno; }
static inline int btrcUnixSocketIsAgain(int err) { return (err == EAGAIN || err == EWOULDBLOCK) ? 1 : 0; }
static inline int btrcUnixSocketIsIntr(int err) { return err == EINTR ? 1 : 0; }
static inline int btrcUnixSocketIsConnAborted(int err) { return err == ECONNABORTED ? 1 : 0; }
static inline int btrcUnixSocketTimedOutErrno(void) { return ETIMEDOUT; }
static inline int btrcUnixSocketPollIn(void) { return POLLIN; }
static inline int btrcUnixSocketPollOut(void) { return POLLOUT; }
static inline const char* btrcUnixSocketErrorText(int code) { return strerror(code); }

#endif
