/* Private primitive ABI; native SOCKET values never cross this boundary. */
#pragma once

void** btrcWinSocketDefaultRegistry(void);
int btrcWinSocketListen(void** registry, int port, int bindAny, int backlog, int* token);
int btrcWinSocketListenAddress(void** registry, long long addressHostOrder, int port, int backlog, int* token);
int btrcWinSocketAccept(void** registry, int listener, int* token);
int btrcWinSocketAcceptAddress(void** registry, int listener, int* token, long long* peerHostOrder);
int btrcWinSocketResolveIPv4(void** registry, const char* host, long long* addressHostOrder);
int btrcWinSocketConnect(void** registry, long long addressHostOrder, int port, int milliseconds, int* token);
int btrcWinSocketPair(void** registry, int* firstToken, int* secondToken);
int btrcWinSocketWait(void** registry, int token, int events, int milliseconds);
int btrcWinSocketWaitAny(void** registry, const int* tokens, const int* eventMasks, int count, int milliseconds);
int btrcWinSocketReceive(void** registry, int token, char* buffer, int capacity, int* received);
int btrcWinSocketSend(void** registry, int token, char* data, int length, int* sent);
int btrcWinSocketSetNoDelay(void** registry, int token, int enabled);
int btrcWinSocketSetKeepAlive(void** registry, int token, int enabled);
int btrcWinSocketSetKeepAliveTiming(void** registry, int token, int idleSeconds, int intervalSeconds, int probes);
int btrcWinSocketSetUnacknowledgedTimeout(void** registry, int token, int milliseconds);
int btrcWinSocketIsOpen(void** registry, int token);
int btrcWinSocketShutdownSend(void** registry, int token);
int btrcWinSocketClose(void** registry, int token);
int btrcWinSocketLocalPort(void** registry, int token);
int btrcWinSocketInheritable(void** registry, int token);
int btrcWinSocketLive(void** registry);
int btrcWinSocketStartups(void** registry);
int btrcWinSocketCleanups(void** registry);
int btrcWinSocketLastErrno(void);
const char* btrcWinSocketErrorText(int code);
