#pragma once

#include <stdlib.h>

static inline void btrcURLSessionRelease(char *received) {
    free(received);
}

void *btrcURLSessionReadAnchors(const char *path);

/* Load custom PEM trust anchors from an optional bundle file and/or SSL_CERT_DIR
 * within remainingMs. Sets *anchorsOut to a retained CFArrayRef (or NULL when
 * neither path is non-empty). Returns 0 on success, -1 on timeout, -5 on error. */
int btrcAppleLoadTrustStore(const char *bundlePath, const char *certDirPath,
                            long long remainingMs, void **anchorsOut);

/* The caller owns the returned body. A negative return is a transport error. */
int btrcURLSessionRequest(const char *method, const char *url, const char *headers, const char *body, int length,
                          int timeoutSeconds, int limit, const char *proxyHost, int proxyPort, const char *bundle, char **received, int *receivedLength);

int btrcURLSessionRequestWithTrust(const char *method, const char *url, const char *headers, const char *body, int length,
                                   int timeoutSeconds, int limit, const char *proxyHost, int proxyPort,
                                   const char *bundle, const char *certDir, char **received, int *receivedLength);

/* Queries CFNetwork system proxy settings for `url`. Writes a newly allocated
 * proxy URL string (freed via btrcURLSessionRelease) to *proxyOut when a
 * manual HTTP/HTTPS/SOCKS proxy applies; returns 1 if found, 0 otherwise. */
int btrcAppleSystemProxy(const char *url, char **proxyOut, int *proxyLength);
