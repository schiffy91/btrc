#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include "ConPTY.h"

#include <limits.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#ifndef PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE
#define PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE 0x00020016u
#endif

typedef void *BtrcHPCON;
typedef HRESULT(WINAPI *BtrcCreatePseudoConsoleFn)(COORD, HANDLE, HANDLE, DWORD, BtrcHPCON *);
typedef HRESULT(WINAPI *BtrcResizePseudoConsoleFn)(BtrcHPCON, COORD);
typedef void(WINAPI *BtrcClosePseudoConsoleFn)(BtrcHPCON);

struct BtrcPTYStorage {
	BtrcHPCON console;
	BtrcResizePseudoConsoleFn resizeFn;
	BtrcClosePseudoConsoleFn closeFn;
	HANDLE hProcess;
	HANDLE hInputWrite;
	HANDLE hOutputRead;
	int started;
	int status;
	char **arguments;
	char **environment;
	int argumentCount;
	int environmentCount;
	char output[4096];
	int outputLength;
};

static wchar_t *conptyUtf8ToWide(const char *utf8) {
	if (utf8 == NULL) { return NULL; }
	int needed = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, utf8, -1, NULL, 0);
	if (needed <= 0) { return NULL; }
	wchar_t *wide = (wchar_t *)malloc((size_t)needed * sizeof(wchar_t));
	if (wide == NULL) { return NULL; }
	if (MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, utf8, -1, wide, needed) != needed) {
		free(wide);
		return NULL;
	}
	return wide;
}

static int conptyAppendQuoted(wchar_t **buf, size_t *len, size_t *cap, const wchar_t *arg) {
	size_t argLen = wcslen(arg);
	int quote = (argLen == 0u);
	for (size_t i = 0; i < argLen; i++) {
		if (arg[i] == L' ' || arg[i] == L'\t' || arg[i] == L'"') { quote = 1; break; }
	}
	size_t worst = *len + argLen * 2u + 4u;
	if (worst > *cap) {
		size_t nextCap = *cap > 0u ? *cap : 256u;
		while (nextCap < worst) { nextCap *= 2u; }
		wchar_t *grown = (wchar_t *)realloc(*buf, nextCap * sizeof(wchar_t));
		if (grown == NULL) { return 0; }
		*buf = grown;
		*cap = nextCap;
	}
	if (*len > 0u) { (*buf)[(*len)++] = L' '; }
	if (!quote) {
		memcpy(*buf + *len, arg, argLen * sizeof(wchar_t));
		*len += argLen;
		(*buf)[*len] = 0;
		return 1;
	}
	(*buf)[(*len)++] = L'"';
	size_t slashes = 0u;
	for (size_t i = 0; i < argLen; i++) {
		if (arg[i] == L'\\') {
			slashes++;
		} else if (arg[i] == L'"') {
			for (size_t s = 0; s < slashes * 2u + 1u; s++) { (*buf)[(*len)++] = L'\\'; }
			(*buf)[(*len)++] = L'"';
			slashes = 0u;
		} else {
			for (size_t s = 0; s < slashes; s++) { (*buf)[(*len)++] = L'\\'; }
			slashes = 0u;
			(*buf)[(*len)++] = arg[i];
		}
	}
	for (size_t s = 0; s < slashes * 2u; s++) { (*buf)[(*len)++] = L'\\'; }
	(*buf)[(*len)++] = L'"';
	(*buf)[*len] = 0;
	return 1;
}

static wchar_t *conptyBuildCommandLine(char **args, int count) {
	wchar_t *buf = NULL;
	size_t len = 0u;
	size_t cap = 0u;
	for (int i = 0; i < count; i++) {
		wchar_t *w = conptyUtf8ToWide(args[i] ? args[i] : "");
		if (w == NULL || !conptyAppendQuoted(&buf, &len, &cap, w)) {
			free(w);
			free(buf);
			return NULL;
		}
		free(w);
	}
	if (buf == NULL) {
		buf = (wchar_t *)calloc(1u, sizeof(wchar_t));
	}
	return buf;
}

static wchar_t *conptyBuildEnvBlock(char **entries, int count) {
	if (count <= 0 || entries == NULL) {
		return (wchar_t *)calloc(2u, sizeof(wchar_t));
	}
	wchar_t **wide = (wchar_t **)calloc((size_t)count, sizeof(wchar_t *));
	if (wide == NULL) { return NULL; }
	size_t total = 2u;
	for (int i = 0; i < count; i++) {
		wide[i] = conptyUtf8ToWide(entries[i]);
		if (wide[i] == NULL) {
			for (int j = 0; j < i; j++) { free(wide[j]); }
			free(wide);
			return NULL;
		}
		total += wcslen(wide[i]) + 1u;
	}
	wchar_t *block = (wchar_t *)calloc(total, sizeof(wchar_t));
	if (block != NULL) {
		size_t pos = 0u;
		for (int i = 0; i < count; i++) {
			size_t n = wcslen(wide[i]);
			memcpy(block + pos, wide[i], (n + 1u) * sizeof(wchar_t));
			pos += n + 1u;
		}
		block[pos] = 0;
	}
	for (int i = 0; i < count; i++) { free(wide[i]); }
	free(wide);
	return block;
}

static void conptyStop(BtrcPTY session) {
	if (session == NULL) { return; }
	if (session->hProcess != NULL) {
		(void)TerminateProcess(session->hProcess, 137u);
	}
	if (session->console != NULL && session->closeFn != NULL) {
		session->closeFn(session->console);
		session->console = NULL;
	}
	if (session->hInputWrite != NULL) {
		CloseHandle(session->hInputWrite);
		session->hInputWrite = NULL;
	}
	if (session->hOutputRead != NULL) {
		CloseHandle(session->hOutputRead);
		session->hOutputRead = NULL;
	}
	if (session->hProcess != NULL) {
		(void)WaitForSingleObject(session->hProcess, 5000);
		CloseHandle(session->hProcess);
		session->hProcess = NULL;
	}
}

BtrcPTY ptyCreate(void) {
	BtrcPTY session = (BtrcPTY)calloc(1, sizeof(*session));
	if (session != NULL) { session->status = -1; }
	return session;
}

void ptyRelease(BtrcPTY session) {
	if (session == NULL) { return; }
	conptyStop(session);
	for (int i = 0; i < session->argumentCount; i++) { free(session->arguments[i]); }
	for (int i = 0; i < session->environmentCount; i++) { free(session->environment[i]); }
	free(session->arguments);
	free(session->environment);
	free(session);
}

int ptyAppend(BtrcPTY session, const char *value, int environment) {
	if (session == NULL || value == NULL || session->started) { return 0; }
	char ***values = environment ? &session->environment : &session->arguments;
	int *count = environment ? &session->environmentCount : &session->argumentCount;
	if (*count >= INT_MAX - 2 || (size_t)*count + 2u > SIZE_MAX / sizeof(char *)) { return 0; }
	size_t len = strlen(value);
	char *copy = (char *)malloc(len + 1u);
	if (copy == NULL) { return 0; }
	memcpy(copy, value, len + 1u);
	char **grown = (char **)realloc(*values, ((size_t)*count + 2u) * sizeof(char *));
	if (grown == NULL) { free(copy); return 0; }
	*values = grown;
	grown[(*count)++] = copy;
	grown[*count] = NULL;
	return 1;
}

int ptyStart(BtrcPTY session, const char *executable) {
	if (session == NULL || executable == NULL || executable[0] == '\0' || session->started || session->argumentCount <= 0) {
		return 0;
	}
	HMODULE kernel32 = GetModuleHandleW(L"kernel32.dll");
	if (kernel32 == NULL) { return 0; }

	BtrcCreatePseudoConsoleFn createFn = NULL;
	BtrcResizePseudoConsoleFn resizeFn = NULL;
	BtrcClosePseudoConsoleFn closeFn = NULL;
	FARPROC pCreate = GetProcAddress(kernel32, "CreatePseudoConsole");
	FARPROC pResize = GetProcAddress(kernel32, "ResizePseudoConsole");
	FARPROC pClose = GetProcAddress(kernel32, "ClosePseudoConsole");
	if (pCreate == NULL || pResize == NULL || pClose == NULL) { return 0; }
	memcpy(&createFn, &pCreate, sizeof(createFn));
	memcpy(&resizeFn, &pResize, sizeof(resizeFn));
	memcpy(&closeFn, &pClose, sizeof(closeFn));

	wchar_t *appPath = conptyUtf8ToWide(executable);
	wchar_t *cmdLine = conptyBuildCommandLine(session->arguments, session->argumentCount);
	wchar_t *envBlock = conptyBuildEnvBlock(session->environment, session->environmentCount);
	if (appPath == NULL || cmdLine == NULL || envBlock == NULL) {
		free(appPath); free(cmdLine); free(envBlock);
		return 0;
	}

	HANDLE inRead = NULL, inWrite = NULL, outRead = NULL, outWrite = NULL;
	if (!CreatePipe(&inRead, &inWrite, NULL, 0) || !CreatePipe(&outRead, &outWrite, NULL, 0)) {
		if (inRead) { CloseHandle(inRead); }
		if (inWrite) { CloseHandle(inWrite); }
		if (outRead) { CloseHandle(outRead); }
		if (outWrite) { CloseHandle(outWrite); }
		free(appPath); free(cmdLine); free(envBlock);
		return 0;
	}

	COORD initialSize;
	initialSize.X = 80;
	initialSize.Y = 24;
	BtrcHPCON console = NULL;
	HRESULT hr = createFn(initialSize, inRead, outWrite, 0, &console);
	CloseHandle(inRead);
	CloseHandle(outWrite);
	if (FAILED(hr) || console == NULL) {
		CloseHandle(inWrite);
		CloseHandle(outRead);
		free(appPath); free(cmdLine); free(envBlock);
		return 0;
	}

	SIZE_T attrSize = 0;
	InitializeProcThreadAttributeList(NULL, 1, 0, &attrSize);
	LPPROC_THREAD_ATTRIBUTE_LIST attrs = (LPPROC_THREAD_ATTRIBUTE_LIST)malloc(attrSize);
	if (attrs == NULL ||
	    !InitializeProcThreadAttributeList(attrs, 1, 0, &attrSize) ||
	    !UpdateProcThreadAttribute(attrs, 0, PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE, console, sizeof(console), NULL, NULL)) {
		if (attrs != NULL) { DeleteProcThreadAttributeList(attrs); free(attrs); }
		closeFn(console);
		CloseHandle(inWrite);
		CloseHandle(outRead);
		free(appPath); free(cmdLine); free(envBlock);
		return 0;
	}

	STARTUPINFOEXW si;
	memset(&si, 0, sizeof(si));
	si.StartupInfo.cb = sizeof(si);
	si.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
	si.lpAttributeList = attrs;

	PROCESS_INFORMATION pi;
	memset(&pi, 0, sizeof(pi));
	BOOL ok = CreateProcessW(
	    appPath,
	    cmdLine,
	    NULL,
	    NULL,
	    FALSE,
	    EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT,
	    envBlock,
	    NULL,
	    &si.StartupInfo,
	    &pi);

	DeleteProcThreadAttributeList(attrs);
	free(attrs);
	free(appPath);
	free(cmdLine);
	free(envBlock);

	if (!ok) {
		closeFn(console);
		CloseHandle(inWrite);
		CloseHandle(outRead);
		return 0;
	}
	CloseHandle(pi.hThread);
	session->console = console;
	session->resizeFn = resizeFn;
	session->closeFn = closeFn;
	session->hProcess = pi.hProcess;
	session->hInputWrite = inWrite;
	session->hOutputRead = outRead;
	session->started = 1;
	return 1;
}

int ptyRead(BtrcPTY session, int milliseconds) {
	if (session == NULL || session->hOutputRead == NULL || milliseconds <= 0) { return -1; }
	session->outputLength = 0;
	ULONGLONG deadline = GetTickCount64() + (ULONGLONG)milliseconds;
	while (1) {
		DWORD avail = 0;
		if (!PeekNamedPipe(session->hOutputRead, NULL, 0, NULL, &avail, NULL)) {
			return -1;
		}
		if (avail > 0) { break; }
		if (GetTickCount64() >= deadline) { return 0; }
		Sleep(5);
	}
	DWORD got = 0;
	if (!ReadFile(session->hOutputRead, session->output, (DWORD)sizeof(session->output), &got, NULL) || got == 0) {
		return -1;
	}
	session->outputLength = (int)got;
	return 1;
}

const void *ptyOutput(BtrcPTY session) {
	return session != NULL ? session->output : NULL;
}

int ptyOutputLength(BtrcPTY session) {
	return session != NULL ? session->outputLength : 0;
}

int ptyWrite(BtrcPTY session, const void *bytes, int length, int offset, int milliseconds) {
	(void)milliseconds;
	if (session == NULL || session->hInputWrite == NULL || bytes == NULL || offset < 0 || length <= offset) {
		return -1;
	}
	DWORD written = 0;
	if (!WriteFile(session->hInputWrite, (const char *)bytes + offset, (DWORD)(length - offset), &written, NULL)) {
		return -1;
	}
	return written > 0 ? (int)written : -1;
}

int ptyEchoDisabled(BtrcPTY session) {
	(void)session;
	return 0;
}

int ptyWait(BtrcPTY session) {
	if (session == NULL) { return -1; }
	if (session->hProcess == NULL) { return session->status; }
	DWORD waited = WaitForSingleObject(session->hProcess, 0);
	if (waited == WAIT_TIMEOUT) { return -2; }
	if (waited != WAIT_OBJECT_0) { return -1; }
	DWORD code = 0;
	if (!GetExitCodeProcess(session->hProcess, &code)) { code = 1; }
	session->status = (int)code;
	CloseHandle(session->hProcess);
	session->hProcess = NULL;
	if (session->console != NULL && session->closeFn != NULL) {
		session->closeFn(session->console);
		session->console = NULL;
	}
	if (session->hInputWrite != NULL) { CloseHandle(session->hInputWrite); session->hInputWrite = NULL; }
	if (session->hOutputRead != NULL) { CloseHandle(session->hOutputRead); session->hOutputRead = NULL; }
	return session->status;
}

int ptyResize(BtrcPTY session, int columns, int rows) {
	if (session == NULL || session->console == NULL || session->resizeFn == NULL || columns <= 0 || rows <= 0) {
		return 0;
	}
	COORD size;
	size.X = (SHORT)(columns > 32767 ? 32767 : columns);
	size.Y = (SHORT)(rows > 32767 ? 32767 : rows);
	return SUCCEEDED(session->resizeFn(session->console, size)) ? 1 : 0;
}
