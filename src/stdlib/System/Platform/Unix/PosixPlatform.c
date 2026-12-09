#if defined(__APPLE__) && !defined(_DARWIN_C_SOURCE)
#define _DARWIN_C_SOURCE 1
#endif
#if defined(__linux__) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE 1
#endif
#include "PosixPlatform.h"

#include <errno.h>
#include <limits.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#if defined(__APPLE__)
#include <TargetConditionals.h>
#include <dlfcn.h>
#include <sys/sysctl.h>
#include <sys/types.h>
#elif defined(__linux__) && !defined(__ANDROID__)
#include <fcntl.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/un.h>
#endif

int btrcPlatformCpuCount(void) {
#if defined(__APPLE__)
	int count = 0;
	size_t size = sizeof(count);
	if (sysctlbyname("hw.logicalcpu", &count, &size, NULL, 0) == 0 && count > 0) {
		return count;
	}
#endif
	long online = sysconf(_SC_NPROCESSORS_ONLN);
	if (online > 0L && online <= (long)INT_MAX) {
		return (int)online;
	}
	return 1;
}

uint64_t btrcPlatformTotalMemoryBytes(void) {
#if defined(__APPLE__)
	uint64_t memsize = 0ULL;
	size_t size = sizeof(memsize);
	if (sysctlbyname("hw.memsize", &memsize, &size, NULL, 0) == 0 && memsize > 0ULL) {
		return memsize;
	}
#endif
#if defined(_SC_PHYS_PAGES) && defined(_SC_PAGE_SIZE)
	long pages = sysconf(_SC_PHYS_PAGES);
	long pageSize = sysconf(_SC_PAGE_SIZE);
	if (pages > 0L && pageSize > 0L) {
		return (uint64_t)pages * (uint64_t)pageSize;
	}
#endif
	return 0ULL;
}

#if defined(__APPLE__) && !TARGET_OS_IPHONE

typedef void* BtrcObjcId;
typedef void* BtrcObjcClass;
typedef void* BtrcObjcSel;

typedef BtrcObjcClass (*BtrcObjcGetClassFn)(const char*);
typedef BtrcObjcSel (*BtrcSelRegisterNameFn)(const char*);
typedef BtrcObjcId (*BtrcMsgId0Fn)(BtrcObjcId, BtrcObjcSel);
typedef BtrcObjcId (*BtrcMsgId1Fn)(BtrcObjcId, BtrcObjcSel, BtrcObjcId);
typedef BtrcObjcId (*BtrcMsgIdCStrFn)(BtrcObjcId, BtrcObjcSel, const char*);
typedef signed char (*BtrcMsgBool0Fn)(BtrcObjcId, BtrcObjcSel);
typedef signed char (*BtrcMsgBool1Fn)(BtrcObjcId, BtrcObjcSel, BtrcObjcId);
typedef void (*BtrcMsgVoid0Fn)(BtrcObjcId, BtrcObjcSel);
typedef void (*BtrcMsgVoid1Fn)(BtrcObjcId, BtrcObjcSel, BtrcObjcId);

static bool btrcAppleWorkspaceAction(const char* path, bool reveal) {
	if (path == NULL || path[0] == '\0') {
		return false;
	}
	char resolved[PATH_MAX];
	if (realpath(path, resolved) == NULL) {
		return false;
	}
	struct stat st;
	if (stat(resolved, &st) != 0) {
		return false;
	}

	void* objcLib = dlopen("/usr/lib/libobjc.A.dylib", RTLD_LAZY | RTLD_LOCAL);
	void* foundationLib = dlopen("/System/Library/Frameworks/Foundation.framework/Foundation", RTLD_LAZY | RTLD_LOCAL);
	if (objcLib == NULL || foundationLib == NULL) {
		return false;
	}

	void* getClassSym = dlsym(objcLib, "objc_getClass");
	void* selRegSym = dlsym(objcLib, "sel_registerName");
	void* msgSendSym = dlsym(objcLib, "objc_msgSend");
	if (getClassSym == NULL || selRegSym == NULL || msgSendSym == NULL) {
		return false;
	}

	BtrcObjcGetClassFn getClassFn = NULL;
	BtrcSelRegisterNameFn selRegFn = NULL;
	BtrcMsgId0Fn msgId0 = NULL;
	BtrcMsgId1Fn msgId1 = NULL;
	BtrcMsgIdCStrFn msgIdCStr = NULL;
	BtrcMsgBool0Fn msgBool0 = NULL;
	BtrcMsgBool1Fn msgBool1 = NULL;
	BtrcMsgVoid0Fn msgVoid0 = NULL;
	BtrcMsgVoid1Fn msgVoid1 = NULL;

	memcpy(&getClassFn, &getClassSym, sizeof(getClassFn));
	memcpy(&selRegFn, &selRegSym, sizeof(selRegFn));
	memcpy(&msgId0, &msgSendSym, sizeof(msgId0));
	memcpy(&msgId1, &msgSendSym, sizeof(msgId1));
	memcpy(&msgIdCStr, &msgSendSym, sizeof(msgIdCStr));
	memcpy(&msgBool0, &msgSendSym, sizeof(msgBool0));
	memcpy(&msgBool1, &msgSendSym, sizeof(msgBool1));
	memcpy(&msgVoid0, &msgSendSym, sizeof(msgVoid0));
	memcpy(&msgVoid1, &msgSendSym, sizeof(msgVoid1));

	BtrcObjcClass poolCls = getClassFn("NSAutoreleasePool");
	BtrcObjcClass strCls = getClassFn("NSString");
	BtrcObjcClass urlCls = getClassFn("NSURL");
	BtrcObjcClass arrCls = getClassFn("NSArray");
	BtrcObjcClass bundleCls = getClassFn("NSBundle");
	if (poolCls == NULL || strCls == NULL || urlCls == NULL || arrCls == NULL || bundleCls == NULL) {
		return false;
	}

	BtrcObjcId pool = msgId0(msgId0(poolCls, selRegFn("alloc")), selRegFn("init"));
	bool ok = false;

	BtrcObjcClass wsCls = getClassFn("NSWorkspace");
	if (wsCls == NULL) {
		BtrcObjcId appKitPath = msgIdCStr(strCls, selRegFn("stringWithUTF8String:"), "/System/Library/Frameworks/AppKit.framework");
		BtrcObjcId bundle = appKitPath != NULL ? msgId1(bundleCls, selRegFn("bundleWithPath:"), appKitPath) : NULL;
		if (bundle != NULL && msgBool0(bundle, selRegFn("load")) != 0) {
			wsCls = getClassFn("NSWorkspace");
		}
	}

	if (wsCls != NULL) {
		BtrcObjcId workspace = msgId0(wsCls, selRegFn("sharedWorkspace"));
		BtrcObjcId pathStr = msgIdCStr(strCls, selRegFn("stringWithUTF8String:"), resolved);
		BtrcObjcId fileUrl = pathStr != NULL ? msgId1(urlCls, selRegFn("fileURLWithPath:"), pathStr) : NULL;
		if (workspace != NULL && fileUrl != NULL) {
			if (reveal) {
				BtrcObjcId urls = msgId1(arrCls, selRegFn("arrayWithObject:"), fileUrl);
				if (urls != NULL) {
					msgVoid1(workspace, selRegFn("activateFileViewerSelectingURLs:"), urls);
					ok = true;
				}
			} else {
				ok = msgBool1(workspace, selRegFn("openURL:"), fileUrl) != 0;
			}
		}
	}

	if (pool != NULL) {
		msgVoid0(pool, selRegFn("drain"));
	}
	return ok;
}

#elif defined(__linux__) && !defined(__ANDROID__)

typedef struct BtrcDBusBuf {
	uint8_t data[4096];
	size_t len;
} BtrcDBusBuf;

static void btrcDbusAlign(BtrcDBusBuf* b, size_t align) {
	while ((b->len % align) != 0U && b->len < sizeof(b->data)) {
		b->data[b->len++] = 0U;
	}
}

static void btrcDbusU32(BtrcDBusBuf* b, uint32_t v) {
	btrcDbusAlign(b, 4U);
	if (b->len + 4U > sizeof(b->data)) {
		return;
	}
	b->data[b->len++] = (uint8_t)(v & 0xFFU);
	b->data[b->len++] = (uint8_t)((v >> 8) & 0xFFU);
	b->data[b->len++] = (uint8_t)((v >> 16) & 0xFFU);
	b->data[b->len++] = (uint8_t)((v >> 24) & 0xFFU);
}

static void btrcDbusStr(BtrcDBusBuf* b, const char* s) {
	size_t n = strlen(s);
	btrcDbusU32(b, (uint32_t)n);
	if (b->len + n + 1U > sizeof(b->data)) {
		return;
	}
	memcpy(b->data + b->len, s, n);
	b->len += n;
	b->data[b->len++] = 0U;
}

static void btrcDbusSig(BtrcDBusBuf* b, const char* s) {
	size_t n = strlen(s);
	if (b->len + n + 2U > sizeof(b->data)) {
		return;
	}
	b->data[b->len++] = (uint8_t)n;
	memcpy(b->data + b->len, s, n);
	b->len += n;
	b->data[b->len++] = 0U;
}

static void btrcDbusHeaderFieldStr(BtrcDBusBuf* b, uint8_t code, const char* sig, const char* val) {
	btrcDbusAlign(b, 8U);
	if (b->len + 1U > sizeof(b->data)) {
		return;
	}
	b->data[b->len++] = code;
	btrcDbusSig(b, sig);
	if (sig[0] == 'g') {
		btrcDbusSig(b, val);
	} else {
		btrcDbusStr(b, val);
	}
}

static void btrcDbusHeaderFieldU32(BtrcDBusBuf* b, uint8_t code, uint32_t val) {
	btrcDbusAlign(b, 8U);
	if (b->len + 1U > sizeof(b->data)) {
		return;
	}
	b->data[b->len++] = code;
	btrcDbusSig(b, "u");
	btrcDbusU32(b, val);
}

static bool btrcDbusSendAll(int fd, const void* buf, size_t len, int attachFd) {
	const uint8_t* ptr = (const uint8_t*)buf;
	size_t sent = 0U;
	bool fdSent = (attachFd < 0);
	while (sent < len) {
		struct pollfd pfd;
		pfd.fd = fd;
		pfd.events = POLLOUT;
		pfd.revents = 0;
		if (poll(&pfd, 1, 2000) <= 0) {
			return false;
		}
		struct msghdr msg;
		memset(&msg, 0, sizeof(msg));
		struct iovec iov;
		iov.iov_base = (void*)(ptr + sent);
		iov.iov_len = len - sent;
		msg.msg_iov = &iov;
		msg.msg_iovlen = 1;
		union {
			char buf[CMSG_SPACE(sizeof(int))];
			struct cmsghdr align;
		} ctrl;
		if (!fdSent) {
			memset(&ctrl, 0, sizeof(ctrl));
			msg.msg_control = ctrl.buf;
			msg.msg_controllen = sizeof(ctrl.buf);
			struct cmsghdr* cmsg = CMSG_FIRSTHDR(&msg);
			cmsg->cmsg_level = SOL_SOCKET;
			cmsg->cmsg_type = SCM_RIGHTS;
			cmsg->cmsg_len = CMSG_LEN(sizeof(int));
			memcpy(CMSG_DATA(cmsg), &attachFd, sizeof(int));
		}
		ssize_t n = sendmsg(fd, &msg, MSG_NOSIGNAL);
		if (n < 0) {
			if (errno == EINTR) {
				continue;
			}
			return false;
		}
		if (n == 0) {
			return false;
		}
		fdSent = true;
		sent += (size_t)n;
	}
	return true;
}

static bool btrcDbusReadLine(int fd, char* out, size_t cap) {
	size_t used = 0U;
	while (used + 1U < cap) {
		struct pollfd pfd;
		pfd.fd = fd;
		pfd.events = POLLIN;
		pfd.revents = 0;
		if (poll(&pfd, 1, 2000) <= 0) {
			return false;
		}
		char ch = 0;
		ssize_t n = recv(fd, &ch, 1U, 0);
		if (n < 0 && errno == EINTR) {
			continue;
		}
		if (n <= 0) {
			return false;
		}
		out[used++] = ch;
		if (ch == '\n') {
			out[used] = '\0';
			return true;
		}
	}
	return false;
}

static bool btrcDbusReadReply(int fd, uint32_t expectedSerial) {
	for (int attempt = 0; attempt < 8; attempt++) {
		uint8_t hdr[16];
		size_t got = 0U;
		while (got < 16U) {
			struct pollfd pfd;
			pfd.fd = fd;
			pfd.events = POLLIN;
			pfd.revents = 0;
			if (poll(&pfd, 1, 2000) <= 0) {
				return false;
			}
			ssize_t n = recv(fd, hdr + got, 16U - got, 0);
			if (n < 0 && errno == EINTR) {
				continue;
			}
			if (n <= 0) {
				return false;
			}
			got += (size_t)n;
		}
		uint8_t msgType = hdr[1];
		uint32_t bodyLen = (uint32_t)hdr[4] | ((uint32_t)hdr[5] << 8) | ((uint32_t)hdr[6] << 16) | ((uint32_t)hdr[7] << 24);
		uint32_t fieldsLen = (uint32_t)hdr[12] | ((uint32_t)hdr[13] << 8) | ((uint32_t)hdr[14] << 16) | ((uint32_t)hdr[15] << 24);
		size_t paddedFields = (fieldsLen + 7U) & ~7U;
		size_t remain = paddedFields + (size_t)bodyLen;
		if (remain > 65536U) {
			return false;
		}
		uint8_t* payload = remain > 0U ? (uint8_t*)malloc(remain) : NULL;
		if (remain > 0U && payload == NULL) {
			return false;
		}
		size_t r = 0U;
		while (r < remain) {
			struct pollfd pfd;
			pfd.fd = fd;
			pfd.events = POLLIN;
			pfd.revents = 0;
			if (poll(&pfd, 1, 2000) <= 0) {
				free(payload);
				return false;
			}
			ssize_t n = recv(fd, payload + r, remain - r, 0);
			if (n < 0 && errno == EINTR) {
				continue;
			}
			if (n <= 0) {
				free(payload);
				return false;
			}
			r += (size_t)n;
		}
		/* Check reply_serial (header field code 5, signature 'u') in fields. */
		uint32_t replySerial = 0U;
		size_t off = 0U;
		while (off + 4U <= fieldsLen && payload != NULL) {
			off = (off + 7U) & ~7U;
			if (off + 3U > fieldsLen) {
				break;
			}
			uint8_t code = payload[off++];
			uint8_t slen = payload[off++];
			if (off + slen + 1U > fieldsLen) {
				break;
			}
			char sig0 = (char)payload[off];
			off += (size_t)slen + 1U;
			if (sig0 == 'u') {
				off = (off + 3U) & ~3U;
				if (off + 4U > fieldsLen) {
					break;
				}
				uint32_t v = (uint32_t)payload[off] | ((uint32_t)payload[off + 1U] << 8) | ((uint32_t)payload[off + 2U] << 16) | ((uint32_t)payload[off + 3U] << 24);
				if (code == 5U) {
					replySerial = v;
				}
				off += 4U;
			} else if (sig0 == 's' || sig0 == 'o') {
				off = (off + 3U) & ~3U;
				if (off + 4U > fieldsLen) {
					break;
				}
				uint32_t nlen = (uint32_t)payload[off] | ((uint32_t)payload[off + 1U] << 8) | ((uint32_t)payload[off + 2U] << 16) | ((uint32_t)payload[off + 3U] << 24);
				off += 4U + (size_t)nlen + 1U;
			} else if (sig0 == 'g') {
				uint8_t glen = payload[off++];
				off += (size_t)glen + 1U;
			} else {
				break;
			}
		}
		free(payload);
		if (replySerial == expectedSerial) {
			return msgType == 2U; /* METHOD_RETURN */
		}
	}
	return false;
}

static bool btrcDbusBuildAndSend(
	int fd,
	uint32_t serial,
	const char* dest,
	const char* path,
	const char* iface,
	const char* member,
	const char* sig,
	const BtrcDBusBuf* body,
	int attachFd
) {
	BtrcDBusBuf fields;
	fields.len = 0U;
	btrcDbusHeaderFieldStr(&fields, 1U, "o", path);
	btrcDbusHeaderFieldStr(&fields, 2U, "s", iface);
	btrcDbusHeaderFieldStr(&fields, 3U, "s", member);
	btrcDbusHeaderFieldStr(&fields, 6U, "s", dest);
	if (sig != NULL && sig[0] != '\0') {
		btrcDbusHeaderFieldStr(&fields, 8U, "g", sig);
	}
	if (attachFd >= 0) {
		btrcDbusHeaderFieldU32(&fields, 9U, 1U);
	}

	BtrcDBusBuf msg;
	msg.len = 0U;
	msg.data[msg.len++] = 'l';
	msg.data[msg.len++] = 1U; /* METHOD_CALL */
	msg.data[msg.len++] = 0U;
	msg.data[msg.len++] = 1U;
	uint32_t bodyLen = body != NULL ? (uint32_t)body->len : 0U;
	btrcDbusU32(&msg, bodyLen);
	btrcDbusU32(&msg, serial);
	btrcDbusU32(&msg, (uint32_t)fields.len);
	if (msg.len + fields.len + 8U + bodyLen > sizeof(msg.data)) {
		return false;
	}
	memcpy(msg.data + msg.len, fields.data, fields.len);
	msg.len += fields.len;
	btrcDbusAlign(&msg, 8U);
	if (bodyLen > 0U) {
		memcpy(msg.data + msg.len, body->data, bodyLen);
		msg.len += bodyLen;
	}
	return btrcDbusSendAll(fd, msg.data, msg.len, attachFd);
}

static int btrcDbusConnectSession(bool wantUnixFds) {
	char sockPath[PATH_MAX];
	sockPath[0] = '\0';
	const char* addr = getenv("DBUS_SESSION_BUS_ADDRESS");
	if (addr != NULL) {
		const char* p = strstr(addr, "unix:path=");
		if (p != NULL) {
			p += 10;
			size_t i = 0U;
			while (p[i] != '\0' && p[i] != ',' && p[i] != ';' && i + 1U < sizeof(sockPath)) {
				sockPath[i] = p[i];
				i++;
			}
			sockPath[i] = '\0';
		}
	}
	if (sockPath[0] == '\0') {
		const char* xdg = getenv("XDG_RUNTIME_DIR");
		if (xdg == NULL || xdg[0] == '\0') {
			return -1;
		}
		snprintf(sockPath, sizeof(sockPath), "%s/bus", xdg);
	}

	int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
	if (fd < 0) {
		return -1;
	}
	struct sockaddr_un sa;
	memset(&sa, 0, sizeof(sa));
	sa.sun_family = AF_UNIX;
	if (strlen(sockPath) >= sizeof(sa.sun_path)) {
		close(fd);
		return -1;
	}
	strcpy(sa.sun_path, sockPath);
	if (connect(fd, (struct sockaddr*)&sa, sizeof(sa)) != 0) {
		close(fd);
		return -1;
	}

	char uidDec[32];
	snprintf(uidDec, sizeof(uidDec), "%lu", (unsigned long)geteuid());
	char uidHex[65];
	size_t uidLen = strlen(uidDec);
	for (size_t i = 0U; i < uidLen; i++) {
		snprintf(uidHex + i * 2U, 3U, "%02x", (unsigned int)(unsigned char)uidDec[i]);
	}
	char authBuf[128];
	authBuf[0] = '\0';
	int authN = snprintf(authBuf + 1, sizeof(authBuf) - 1U, "AUTH EXTERNAL %s\r\n", uidHex);
	if (authN <= 0 || !btrcDbusSendAll(fd, authBuf, (size_t)authN + 1U, -1)) {
		close(fd);
		return -1;
	}
	char line[256];
	if (!btrcDbusReadLine(fd, line, sizeof(line)) || strncmp(line, "OK ", 3U) != 0) {
		close(fd);
		return -1;
	}
	if (wantUnixFds) {
		const char* neg = "NEGOTIATE_UNIX_FD\r\n";
		if (!btrcDbusSendAll(fd, neg, strlen(neg), -1) || !btrcDbusReadLine(fd, line, sizeof(line)) || strncmp(line, "AGREE_UNIX_FD", 13U) != 0) {
			close(fd);
			return -1;
		}
	}
	const char* begin = "BEGIN\r\n";
	if (!btrcDbusSendAll(fd, begin, strlen(begin), -1)) {
		close(fd);
		return -1;
	}
	if (!btrcDbusBuildAndSend(fd, 1U, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "Hello", NULL, NULL, -1) ||
		!btrcDbusReadReply(fd, 1U)) {
		close(fd);
		return -1;
	}
	return fd;
}

static bool btrcEncodeFileUri(const char* path, char* out, size_t cap) {
	static const char hex[] = "0123456789ABCDEF";
	size_t used = 0U;
	const char* prefix = "file://";
	size_t plen = strlen(prefix);
	if (plen + 1U >= cap) {
		return false;
	}
	memcpy(out, prefix, plen);
	used = plen;
	for (const unsigned char* p = (const unsigned char*)path; *p != '\0'; p++) {
		unsigned char c = *p;
		bool safe = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') ||
			c == '/' || c == '-' || c == '_' || c == '.' || c == '~';
		if (safe) {
			if (used + 2U > cap) {
				return false;
			}
			out[used++] = (char)c;
		} else {
			if (used + 4U > cap) {
				return false;
			}
			out[used++] = '%';
			out[used++] = hex[(c >> 4) & 0x0FU];
			out[used++] = hex[c & 0x0FU];
		}
	}
	out[used] = '\0';
	return true;
}

static bool btrcLinuxOpenPath(const char* path) {
	char resolved[PATH_MAX];
	if (path == NULL || path[0] == '\0' || realpath(path, resolved) == NULL) {
		return false;
	}
	int fileFd = open(resolved, O_RDONLY | O_CLOEXEC);
	if (fileFd < 0) {
		return false;
	}
	int busFd = btrcDbusConnectSession(true);
	if (busFd < 0) {
		close(fileFd);
		return false;
	}
	BtrcDBusBuf body;
	body.len = 0U;
	btrcDbusStr(&body, ""); /* parent_window */
	btrcDbusU32(&body, 0U); /* unix fd index 0 */
	btrcDbusU32(&body, 0U); /* empty a{sv} options */
	bool ok = btrcDbusBuildAndSend(
		busFd,
		2U,
		"org.freedesktop.portal.Desktop",
		"/org/freedesktop/portal/desktop",
		"org.freedesktop.portal.OpenURI",
		"OpenFile",
		"sha{sv}",
		&body,
		fileFd
	) && btrcDbusReadReply(busFd, 2U);
	close(fileFd);
	close(busFd);
	return ok;
}

static bool btrcLinuxRevealPath(const char* path) {
	char resolved[PATH_MAX];
	if (path == NULL || path[0] == '\0' || realpath(path, resolved) == NULL) {
		return false;
	}
	char uri[PATH_MAX * 3];
	if (!btrcEncodeFileUri(resolved, uri, sizeof(uri))) {
		return false;
	}
	int busFd = btrcDbusConnectSession(false);
	if (busFd < 0) {
		return false;
	}
	BtrcDBusBuf arr;
	arr.len = 0U;
	btrcDbusStr(&arr, uri);
	BtrcDBusBuf body;
	body.len = 0U;
	btrcDbusU32(&body, (uint32_t)arr.len);
	if (body.len + arr.len < sizeof(body.data)) {
		memcpy(body.data + body.len, arr.data, arr.len);
		body.len += arr.len;
	}
	btrcDbusStr(&body, ""); /* startup_id */
	bool ok = btrcDbusBuildAndSend(
		busFd,
		2U,
		"org.freedesktop.FileManager1",
		"/org/freedesktop/FileManager1",
		"org.freedesktop.FileManager1",
		"ShowItems",
		"ass",
		&body,
		-1
	) && btrcDbusReadReply(busFd, 2U);
	close(busFd);
	return ok;
}

#endif

bool btrcPlatformOpenPath(const char* path) {
#if defined(__APPLE__) && !TARGET_OS_IPHONE
	return btrcAppleWorkspaceAction(path, false);
#elif defined(__linux__) && !defined(__ANDROID__)
	return btrcLinuxOpenPath(path);
#else
	(void)path;
	return false;
#endif
}

bool btrcPlatformRevealPath(const char* path) {
#if defined(__APPLE__) && !TARGET_OS_IPHONE
	return btrcAppleWorkspaceAction(path, true);
#elif defined(__linux__) && !defined(__ANDROID__)
	return btrcLinuxRevealPath(path);
#else
	(void)path;
	return false;
#endif
}
