#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include "Win32Process.h"

#include <ctype.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

/* Error codes returned through *errorCodeOut:
 * 1 = not found, 2 = error log open failed, 3 = pipe/resource failure, 4 = CreateProcessW failed. */

static wchar_t *winUtf8ToWide(const char *utf8) {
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

static char *winWideToUtf8(const wchar_t *wide) {
	if (wide == NULL) { return NULL; }
	int needed = WideCharToMultiByte(CP_UTF8, 0, wide, -1, NULL, 0, NULL, NULL);
	if (needed <= 0) { return NULL; }
	char *utf8 = (char *)malloc((size_t)needed);
	if (utf8 == NULL) { return NULL; }
	if (WideCharToMultiByte(CP_UTF8, 0, wide, -1, utf8, needed, NULL, NULL) != needed) {
		free(utf8);
		return NULL;
	}
	return utf8;
}

static int winWideEqI(const wchar_t *a, size_t aLen, const wchar_t *b, size_t bLen) {
	if (aLen != bLen) { return 0; }
	for (size_t i = 0; i < aLen; i++) {
		wint_t ca = towlower((wint_t)a[i]);
		wint_t cb = towlower((wint_t)b[i]);
		if (ca != cb) { return 0; }
	}
	return 1;
}

static int winWideCmpI(const wchar_t *a, const wchar_t *b) {
	while (*a != 0 && *b != 0) {
		wint_t ca = towlower((wint_t)*a);
		wint_t cb = towlower((wint_t)*b);
		if (ca != cb) { return ca < cb ? -1 : 1; }
		a++;
		b++;
	}
	return *a == *b ? 0 : (*a == 0 ? -1 : 1);
}

static int winEnvEntryCompare(const void *lhs, const void *rhs) {
	const wchar_t *a = *(const wchar_t *const *)lhs;
	const wchar_t *b = *(const wchar_t *const *)rhs;
	return winWideCmpI(a, b);
}

static size_t winEnvNameLen(const wchar_t *entry) {
	const wchar_t *eq = wcschr(entry, L'=');
	if (eq == entry && entry[0] == L'=') {
		eq = wcschr(entry + 1, L'=');
	}
	return eq != NULL ? (size_t)(eq - entry) : wcslen(entry);
}

static int winFileExistsNotDir(const wchar_t *path) {
	DWORD attr = GetFileAttributesW(path);
	return attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

static wchar_t *winDupWide(const wchar_t *s) {
	size_t n = wcslen(s);
	wchar_t *copy = (wchar_t *)malloc((n + 1u) * sizeof(wchar_t));
	if (copy != NULL) { memcpy(copy, s, (n + 1u) * sizeof(wchar_t)); }
	return copy;
}

/* Builds a sorted UTF-16 environment block (double-NUL terminated) merging
 * inherited environment with overrides and unsets. Caller frees the result. */
static wchar_t *winBuildEnvBlock(
    char **envOverrides,
    int envCount,
    char **envUnsets,
    int unsetCount,
    wchar_t **outPathValue,
    wchar_t **outPathExtValue) {
	if (outPathValue != NULL) { *outPathValue = NULL; }
	if (outPathExtValue != NULL) { *outPathExtValue = NULL; }

	wchar_t **unsetsW = NULL;
	if (unsetCount > 0 && envUnsets != NULL) {
		unsetsW = (wchar_t **)calloc((size_t)unsetCount, sizeof(wchar_t *));
		if (unsetsW == NULL) { return NULL; }
		for (int i = 0; i < unsetCount; i++) {
			unsetsW[i] = winUtf8ToWide(envUnsets[i]);
			if (unsetsW[i] == NULL) {
				for (int j = 0; j < i; j++) { free(unsetsW[j]); }
				free(unsetsW);
				return NULL;
			}
		}
	}

	wchar_t **overridesW = NULL;
	if (envCount > 0 && envOverrides != NULL) {
		overridesW = (wchar_t **)calloc((size_t)envCount, sizeof(wchar_t *));
		if (overridesW == NULL) {
			for (int j = 0; j < unsetCount; j++) { free(unsetsW[j]); }
			free(unsetsW);
			return NULL;
		}
		for (int i = 0; i < envCount; i++) {
			overridesW[i] = winUtf8ToWide(envOverrides[i]);
			if (overridesW[i] == NULL) {
				for (int j = 0; j < i; j++) { free(overridesW[j]); }
				free(overridesW);
				for (int j = 0; j < unsetCount; j++) { free(unsetsW[j]); }
				free(unsetsW);
				return NULL;
			}
		}
	}

	size_t cap = 64u;
	size_t count = 0u;
	wchar_t **entries = (wchar_t **)calloc(cap, sizeof(wchar_t *));
	if (entries == NULL) {
		for (int j = 0; j < envCount; j++) { free(overridesW[j]); }
		free(overridesW);
		for (int j = 0; j < unsetCount; j++) { free(unsetsW[j]); }
		free(unsetsW);
		return NULL;
	}

	LPWCH rawEnv = GetEnvironmentStringsW();
	if (rawEnv != NULL) {
		const wchar_t *p = rawEnv;
		while (*p != 0) {
			size_t len = wcslen(p);
			size_t nameLen = winEnvNameLen(p);
			int drop = 0;
			for (int i = 0; i < unsetCount; i++) {
				if (winWideEqI(p, nameLen, unsetsW[i], wcslen(unsetsW[i]))) { drop = 1; break; }
			}
			if (!drop) {
				for (int i = 0; i < envCount; i++) {
					if (winWideEqI(p, nameLen, overridesW[i], winEnvNameLen(overridesW[i]))) { drop = 1; break; }
				}
			}
			if (!drop) {
				if (count == cap) {
					cap *= 2u;
					wchar_t **grown = (wchar_t **)realloc(entries, cap * sizeof(wchar_t *));
					if (grown == NULL) { break; }
					entries = grown;
				}
				wchar_t *dup = winDupWide(p);
				if (dup != NULL) { entries[count++] = dup; }
			}
			p += len + 1u;
		}
		FreeEnvironmentStringsW(rawEnv);
	}

	for (int i = 0; i < envCount; i++) {
		if (count == cap) {
			cap *= 2u;
			wchar_t **grown = (wchar_t **)realloc(entries, cap * sizeof(wchar_t *));
			if (grown == NULL) { break; }
			entries = grown;
		}
		entries[count++] = overridesW[i];
		overridesW[i] = NULL;
	}
	free(overridesW);
	for (int i = 0; i < unsetCount; i++) { free(unsetsW[i]); }
	free(unsetsW);

	if (count > 1u) { qsort(entries, count, sizeof(wchar_t *), winEnvEntryCompare); }

	size_t totalUnits = 2u;
	for (size_t i = 0; i < count; i++) {
		totalUnits += wcslen(entries[i]) + 1u;
		size_t nameLen = winEnvNameLen(entries[i]);
		if (outPathValue != NULL && *outPathValue == NULL && winWideEqI(entries[i], nameLen, L"PATH", 4u)) {
			const wchar_t *eq = wcschr(entries[i], L'=');
			if (eq != NULL) { *outPathValue = winDupWide(eq + 1); }
		}
		if (outPathExtValue != NULL && *outPathExtValue == NULL && winWideEqI(entries[i], nameLen, L"PATHEXT", 7u)) {
			const wchar_t *eq = wcschr(entries[i], L'=');
			if (eq != NULL) { *outPathExtValue = winDupWide(eq + 1); }
		}
	}

	wchar_t *block = (wchar_t *)calloc(totalUnits, sizeof(wchar_t));
	if (block != NULL) {
		size_t pos = 0u;
		for (size_t i = 0; i < count; i++) {
			size_t len = wcslen(entries[i]);
			memcpy(block + pos, entries[i], (len + 1u) * sizeof(wchar_t));
			pos += len + 1u;
		}
		block[pos] = 0;
	}
	for (size_t i = 0; i < count; i++) { free(entries[i]); }
	free(entries);
	return block;
}

static wchar_t *winTryWithExtensions(const wchar_t *candidate, const wchar_t *pathExt) {
	if (winFileExistsNotDir(candidate)) {
		DWORD fullLen = GetFullPathNameW(candidate, 0, NULL, NULL);
		if (fullLen > 0) {
			wchar_t *full = (wchar_t *)malloc((size_t)fullLen * sizeof(wchar_t));
			if (full != NULL && GetFullPathNameW(candidate, fullLen, full, NULL) > 0) { return full; }
			free(full);
		}
		return winDupWide(candidate);
	}
	const wchar_t *exts = (pathExt != NULL && pathExt[0] != 0) ? pathExt : L".COM;.EXE;.BAT;.CMD";
	size_t baseLen = wcslen(candidate);
	const wchar_t *p = exts;
	while (*p != 0) {
		while (*p == L';') { p++; }
		if (*p == 0) { break; }
		const wchar_t *end = wcschr(p, L';');
		size_t extLen = end != NULL ? (size_t)(end - p) : wcslen(p);
		if (extLen > 0) {
			wchar_t *joined = (wchar_t *)malloc((baseLen + extLen + 1u) * sizeof(wchar_t));
			if (joined != NULL) {
				memcpy(joined, candidate, baseLen * sizeof(wchar_t));
				memcpy(joined + baseLen, p, extLen * sizeof(wchar_t));
				joined[baseLen + extLen] = 0;
				if (winFileExistsNotDir(joined)) {
					DWORD fullLen = GetFullPathNameW(joined, 0, NULL, NULL);
					if (fullLen > 0) {
						wchar_t *full = (wchar_t *)malloc((size_t)fullLen * sizeof(wchar_t));
						if (full != NULL && GetFullPathNameW(joined, fullLen, full, NULL) > 0) {
							free(joined);
							return full;
						}
						free(full);
					}
					return joined;
				}
				free(joined);
			}
		}
		if (end == NULL) { break; }
		p = end + 1;
	}
	return NULL;
}

static wchar_t *winFindExecutableWide(
    const char *executable,
    const char *cwd,
    char **envOverrides,
    int envCount,
    char **envUnsets,
    int unsetCount) {
	if (executable == NULL || executable[0] == '\0') { return NULL; }
	wchar_t *exeW = winUtf8ToWide(executable);
	if (exeW == NULL) { return NULL; }

	wchar_t *pathW = NULL;
	wchar_t *pathExtW = NULL;
	wchar_t *block = winBuildEnvBlock(envOverrides, envCount, envUnsets, unsetCount, &pathW, &pathExtW);
	free(block);

	int hasSep = (wcschr(exeW, L'/') != NULL || wcschr(exeW, L'\\') != NULL || wcschr(exeW, L':') != NULL);
	wchar_t *found = NULL;

	if (hasSep) {
		int isAbs = (exeW[0] == L'\\' || exeW[0] == L'/' || (exeW[0] != 0 && exeW[1] == L':'));
		if (!isAbs && cwd != NULL && cwd[0] != '\0') {
			wchar_t *cwdW = winUtf8ToWide(cwd);
			if (cwdW != NULL) {
				size_t cl = wcslen(cwdW);
				size_t el = wcslen(exeW);
				wchar_t *joined = (wchar_t *)malloc((cl + 1u + el + 1u) * sizeof(wchar_t));
				if (joined != NULL) {
					memcpy(joined, cwdW, cl * sizeof(wchar_t));
					size_t pos = cl;
					if (pos > 0 && joined[pos - 1] != L'\\' && joined[pos - 1] != L'/') { joined[pos++] = L'\\'; }
					memcpy(joined + pos, exeW, (el + 1u) * sizeof(wchar_t));
					found = winTryWithExtensions(joined, pathExtW);
					free(joined);
				}
				free(cwdW);
			}
		} else {
			found = winTryWithExtensions(exeW, pathExtW);
		}
	} else if (pathW != NULL && pathW[0] != 0) {
		size_t exeLen = wcslen(exeW);
		const wchar_t *p = pathW;
		while (*p != 0 && found == NULL) {
			while (*p == L';') { p++; }
			if (*p == 0) { break; }
			const wchar_t *end = wcschr(p, L';');
			size_t dirLen = end != NULL ? (size_t)(end - p) : wcslen(p);
			if (dirLen > 0) {
				if (dirLen >= 2u && p[0] == L'"' && p[dirLen - 1] == L'"') {
					p++;
					dirLen -= 2u;
				}
				if (dirLen > 0) {
					wchar_t *cand = (wchar_t *)malloc((dirLen + 1u + exeLen + 1u) * sizeof(wchar_t));
					if (cand != NULL) {
						memcpy(cand, p, dirLen * sizeof(wchar_t));
						size_t pos = dirLen;
						if (cand[pos - 1] != L'\\' && cand[pos - 1] != L'/') { cand[pos++] = L'\\'; }
						memcpy(cand + pos, exeW, (exeLen + 1u) * sizeof(wchar_t));
						found = winTryWithExtensions(cand, pathExtW);
						free(cand);
					}
				}
			}
			if (end == NULL) { break; }
			p = end + 1;
		}
	}

	free(exeW);
	free(pathW);
	free(pathExtW);
	return found;
}

char *btrcWinFindExecutable(
    const char *executable,
    const char *cwd,
    char **envOverrides,
    int envCount,
    char **envUnsets,
    int unsetCount) {
	wchar_t *found = winFindExecutableWide(executable, cwd, envOverrides, envCount, envUnsets, unsetCount);
	if (found == NULL) { return NULL; }
	char *utf8 = winWideToUtf8(found);
	free(found);
	return utf8;
}

static int winAppendQuotedArg(wchar_t **buf, size_t *len, size_t *cap, const wchar_t *arg) {
	size_t argLen = wcslen(arg);
	int needsQuotes = (argLen == 0u);
	for (size_t i = 0; i < argLen; i++) {
		if (arg[i] == L' ' || arg[i] == L'\t' || arg[i] == L'"') { needsQuotes = 1; break; }
	}
	size_t worst = *len + argLen * 2u + 4u;
	if (worst > *cap) {
		size_t nextCap = (*cap > 0u ? *cap : 256u);
		while (nextCap < worst) { nextCap *= 2u; }
		wchar_t *grown = (wchar_t *)realloc(*buf, nextCap * sizeof(wchar_t));
		if (grown == NULL) { return 0; }
		*buf = grown;
		*cap = nextCap;
	}
	if (*len > 0u) { (*buf)[(*len)++] = L' '; }
	if (!needsQuotes) {
		memcpy(*buf + *len, arg, argLen * sizeof(wchar_t));
		*len += argLen;
		(*buf)[*len] = 0;
		return 1;
	}
	(*buf)[(*len)++] = L'"';
	size_t backslashes = 0u;
	for (size_t i = 0; i < argLen; i++) {
		if (arg[i] == L'\\') {
			backslashes++;
		} else if (arg[i] == L'"') {
			for (size_t b = 0; b < backslashes * 2u + 1u; b++) { (*buf)[(*len)++] = L'\\'; }
			(*buf)[(*len)++] = L'"';
			backslashes = 0u;
		} else {
			for (size_t b = 0; b < backslashes; b++) { (*buf)[(*len)++] = L'\\'; }
			backslashes = 0u;
			(*buf)[(*len)++] = arg[i];
		}
	}
	for (size_t b = 0; b < backslashes * 2u; b++) { (*buf)[(*len)++] = L'\\'; }
	(*buf)[(*len)++] = L'"';
	(*buf)[*len] = 0;
	return 1;
}

static wchar_t *winBuildCommandLine(char **argv, int argc) {
	wchar_t *buf = NULL;
	size_t len = 0u;
	size_t cap = 0u;
	for (int i = 0; i < argc; i++) {
		wchar_t *argW = winUtf8ToWide(argv[i] != NULL ? argv[i] : "");
		if (argW == NULL || !winAppendQuotedArg(&buf, &len, &cap, argW)) {
			free(argW);
			free(buf);
			return NULL;
		}
		free(argW);
	}
	if (buf == NULL) { return winDupWide(L""); }
	return buf;
}

static HANDLE winCreateKillJob(void) {
	HANDLE job = CreateJobObjectW(NULL, NULL);
	if (job == NULL) { return NULL; }
	JOBOBJECT_EXTENDED_LIMIT_INFORMATION info;
	memset(&info, 0, sizeof(info));
	info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
	if (!SetInformationJobObject(job, JobObjectExtendedLimitInformation, &info, sizeof(info))) {
		CloseHandle(job);
		return NULL;
	}
	return job;
}

static HANDLE winOpenNul(int forWrite) {
	SECURITY_ATTRIBUTES sa;
	memset(&sa, 0, sizeof(sa));
	sa.nLength = sizeof(sa);
	sa.bInheritHandle = TRUE;
	return CreateFileW(
	    L"NUL",
	    forWrite ? GENERIC_WRITE : GENERIC_READ,
	    FILE_SHARE_READ | FILE_SHARE_WRITE,
	    &sa,
	    OPEN_EXISTING,
	    FILE_ATTRIBUTE_NORMAL,
	    NULL);
}

/* -------------------------------------------------------------------------- */
/* PipeProcess                                                                */
/* -------------------------------------------------------------------------- */

struct BtrcWinPipeSessionStorage {
	HANDLE hProcess;
	HANDLE hJob;
	HANDLE hStdinWrite;
	HANDLE hStdoutRead;
	DWORD pid;
	int waited;
	int exitCode;
	unsigned char readBuf[65536];
	int readLen;
};

BtrcWinPipeSession btrcWinPipeOpen(
    const char *executable,
    char **argv,
    int argc,
    const char *errorLog,
    const char *cwd,
    char **envOverrides,
    int envCount,
    char **envUnsets,
    int unsetCount,
    int *errorCodeOut) {
	if (errorCodeOut != NULL) { *errorCodeOut = 0; }
	wchar_t *appPath = winFindExecutableWide(executable, cwd, envOverrides, envCount, envUnsets, unsetCount);
	if (appPath == NULL) {
		if (errorCodeOut != NULL) { *errorCodeOut = 1; }
		return NULL;
	}
	wchar_t *cmdLine = winBuildCommandLine(argv, argc);
	wchar_t *envBlock = winBuildEnvBlock(envOverrides, envCount, envUnsets, unsetCount, NULL, NULL);
	wchar_t *cwdW = (cwd != NULL && cwd[0] != '\0') ? winUtf8ToWide(cwd) : NULL;
	if (cmdLine == NULL || envBlock == NULL || (cwd != NULL && cwd[0] != '\0' && cwdW == NULL)) {
		free(appPath);
		free(cmdLine);
		free(envBlock);
		free(cwdW);
		if (errorCodeOut != NULL) { *errorCodeOut = 3; }
		return NULL;
	}

	SECURITY_ATTRIBUTES sa;
	memset(&sa, 0, sizeof(sa));
	sa.nLength = sizeof(sa);
	sa.bInheritHandle = TRUE;

	HANDLE inRead = NULL;
	HANDLE inWrite = NULL;
	HANDLE outRead = NULL;
	HANDLE outWrite = NULL;
	HANDLE errHandle = NULL;
	int ownsErr = 0;

	if (!CreatePipe(&inRead, &inWrite, &sa, 0) || !SetHandleInformation(inWrite, HANDLE_FLAG_INHERIT, 0)) {
		if (inRead) { CloseHandle(inRead); }
		if (inWrite) { CloseHandle(inWrite); }
		free(appPath); free(cmdLine); free(envBlock); free(cwdW);
		if (errorCodeOut != NULL) { *errorCodeOut = 3; }
		return NULL;
	}
	if (!CreatePipe(&outRead, &outWrite, &sa, 0) || !SetHandleInformation(outRead, HANDLE_FLAG_INHERIT, 0)) {
		CloseHandle(inRead); CloseHandle(inWrite);
		if (outRead) { CloseHandle(outRead); }
		if (outWrite) { CloseHandle(outWrite); }
		free(appPath); free(cmdLine); free(envBlock); free(cwdW);
		if (errorCodeOut != NULL) { *errorCodeOut = 3; }
		return NULL;
	}
	if (errorLog != NULL && errorLog[0] != '\0') {
		wchar_t *errW = winUtf8ToWide(errorLog);
		if (errW != NULL) {
			errHandle = CreateFileW(errW, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
			free(errW);
		}
		if (errHandle == NULL || errHandle == INVALID_HANDLE_VALUE) {
			CloseHandle(inRead); CloseHandle(inWrite); CloseHandle(outRead); CloseHandle(outWrite);
			free(appPath); free(cmdLine); free(envBlock); free(cwdW);
			if (errorCodeOut != NULL) { *errorCodeOut = 2; }
			return NULL;
		}
		ownsErr = 1;
	} else {
		HANDLE stdErr = GetStdHandle(STD_ERROR_HANDLE);
		if (stdErr != NULL && stdErr != INVALID_HANDLE_VALUE) {
			if (DuplicateHandle(GetCurrentProcess(), stdErr, GetCurrentProcess(), &errHandle, 0, TRUE, DUPLICATE_SAME_ACCESS)) {
				ownsErr = 1;
			}
		}
		if (errHandle == NULL) {
			errHandle = winOpenNul(1);
			ownsErr = (errHandle != NULL && errHandle != INVALID_HANDLE_VALUE);
		}
	}

	HANDLE inheritList[3];
	DWORD inheritCount = 0;
	inheritList[inheritCount++] = inRead;
	inheritList[inheritCount++] = outWrite;
	if (errHandle != NULL && errHandle != INVALID_HANDLE_VALUE) { inheritList[inheritCount++] = errHandle; }

	SIZE_T attrSize = 0;
	InitializeProcThreadAttributeList(NULL, 1, 0, &attrSize);
	LPPROC_THREAD_ATTRIBUTE_LIST attrList = (LPPROC_THREAD_ATTRIBUTE_LIST)malloc(attrSize);
	int attrReady = attrList != NULL &&
	                InitializeProcThreadAttributeList(attrList, 1, 0, &attrSize) &&
	                UpdateProcThreadAttribute(attrList, 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST, inheritList, inheritCount * sizeof(HANDLE), NULL, NULL);

	STARTUPINFOEXW si;
	memset(&si, 0, sizeof(si));
	si.StartupInfo.cb = attrReady ? (DWORD)sizeof(STARTUPINFOEXW) : (DWORD)sizeof(STARTUPINFOW);
	si.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
	si.StartupInfo.hStdInput = inRead;
	si.StartupInfo.hStdOutput = outWrite;
	si.StartupInfo.hStdError = errHandle;
	if (attrReady) { si.lpAttributeList = attrList; }

	PROCESS_INFORMATION pi;
	memset(&pi, 0, sizeof(pi));
	DWORD createFlags = CREATE_UNICODE_ENVIRONMENT | CREATE_SUSPENDED | CREATE_NEW_PROCESS_GROUP;
	if (attrReady) { createFlags |= EXTENDED_STARTUPINFO_PRESENT; }

	BOOL ok = CreateProcessW(appPath, cmdLine, NULL, NULL, TRUE, createFlags, envBlock, cwdW, &si.StartupInfo, &pi);

	if (attrReady) { DeleteProcThreadAttributeList(attrList); }
	free(attrList);
	CloseHandle(inRead);
	CloseHandle(outWrite);
	if (ownsErr && errHandle != NULL && errHandle != INVALID_HANDLE_VALUE) { CloseHandle(errHandle); }
	free(appPath);
	free(cmdLine);
	free(envBlock);
	free(cwdW);

	if (!ok) {
		CloseHandle(inWrite);
		CloseHandle(outRead);
		if (errorCodeOut != NULL) { *errorCodeOut = 4; }
		return NULL;
	}

	HANDLE job = winCreateKillJob();
	if (job != NULL && !AssignProcessToJobObject(job, pi.hProcess)) {
		CloseHandle(job);
		job = NULL;
	}
	ResumeThread(pi.hThread);
	CloseHandle(pi.hThread);

	BtrcWinPipeSession session = (BtrcWinPipeSession)calloc(1, sizeof(*session));
	if (session == NULL) {
		if (job != NULL) { TerminateJobObject(job, 137); CloseHandle(job); }
		TerminateProcess(pi.hProcess, 137);
		CloseHandle(pi.hProcess);
		CloseHandle(inWrite);
		CloseHandle(outRead);
		if (errorCodeOut != NULL) { *errorCodeOut = 3; }
		return NULL;
	}
	session->hProcess = pi.hProcess;
	session->hJob = job;
	session->hStdinWrite = inWrite;
	session->hStdoutRead = outRead;
	session->pid = pi.dwProcessId;
	return session;
}

int btrcWinPipePid(BtrcWinPipeSession session) {
	if (session == NULL || session->hProcess == NULL || session->waited) { return -1; }
	return (int)session->pid;
}

int btrcWinPipeWrite(BtrcWinPipeSession session, const char *data, int length) {
	if (session == NULL || session->hStdinWrite == NULL) { return -2; }
	if (data == NULL || length <= 0) { return 0; }
	int offset = 0;
	while (offset < length) {
		DWORD written = 0;
		if (!WriteFile(session->hStdinWrite, data + offset, (DWORD)(length - offset), &written, NULL)) {
			return -1;
		}
		if (written == 0) { return -1; }
		offset += (int)written;
	}
	return offset;
}

int btrcWinPipeRead(BtrcWinPipeSession session, int timeoutMs) {
	if (session == NULL || session->hStdoutRead == NULL) { return 0; }
	session->readLen = 0;
	if (timeoutMs >= 0) {
		ULONGLONG deadline = GetTickCount64() + (ULONGLONG)timeoutMs;
		while (1) {
			DWORD avail = 0;
			if (!PeekNamedPipe(session->hStdoutRead, NULL, 0, NULL, &avail, NULL)) {
				DWORD err = GetLastError();
				if (err == ERROR_BROKEN_PIPE || err == ERROR_PIPE_NOT_CONNECTED) { return 0; }
				return -2;
			}
			if (avail > 0) { break; }
			if (GetTickCount64() >= deadline) { return -1; }
			Sleep(5);
		}
	}
	DWORD got = 0;
	if (!ReadFile(session->hStdoutRead, session->readBuf, (DWORD)sizeof(session->readBuf), &got, NULL)) {
		DWORD err = GetLastError();
		if (err == ERROR_BROKEN_PIPE || err == ERROR_HANDLE_EOF) { return 0; }
		return -2;
	}
	session->readLen = (int)got;
	return (int)got;
}

int btrcWinPipeReadLength(BtrcWinPipeSession session) {
	return session != NULL ? session->readLen : 0;
}

const unsigned char *btrcWinPipeReadBytes(BtrcWinPipeSession session) {
	return (session != NULL && session->readLen > 0) ? session->readBuf : NULL;
}

void btrcWinPipeCloseInput(BtrcWinPipeSession session) {
	if (session != NULL && session->hStdinWrite != NULL) {
		CloseHandle(session->hStdinWrite);
		session->hStdinWrite = NULL;
	}
}

int btrcWinPipeWait(BtrcWinPipeSession session, int timeoutMs) {
	if (session == NULL) { return -1; }
	if (session->waited) { return session->exitCode; }
	if (session->hProcess == NULL) { return 0; }
	DWORD waitMs = timeoutMs < 0 ? INFINITE : (DWORD)timeoutMs;
	DWORD res = WaitForSingleObject(session->hProcess, waitMs);
	if (res == WAIT_TIMEOUT) { return -2; }
	if (res != WAIT_OBJECT_0) { return -1; }
	DWORD code = 0;
	if (!GetExitCodeProcess(session->hProcess, &code)) { code = 1; }
	CloseHandle(session->hProcess);
	session->hProcess = NULL;
	if (session->hJob != NULL) { CloseHandle(session->hJob); session->hJob = NULL; }
	session->waited = 1;
	session->exitCode = (int)code;
	return session->exitCode;
}

void btrcWinPipeKill(BtrcWinPipeSession session) {
	if (session == NULL) { return; }
	if (session->hJob != NULL) { (void)TerminateJobObject(session->hJob, 137); }
	if (session->hProcess != NULL) { (void)TerminateProcess(session->hProcess, 137); }
}

void btrcWinPipeClose(BtrcWinPipeSession session) {
	if (session == NULL) { return; }
	btrcWinPipeCloseInput(session);
	if (session->hStdoutRead != NULL) {
		CloseHandle(session->hStdoutRead);
		session->hStdoutRead = NULL;
	}
	if (!session->waited && session->hProcess != NULL) {
		btrcWinPipeKill(session);
		(void)WaitForSingleObject(session->hProcess, 5000);
		CloseHandle(session->hProcess);
		session->hProcess = NULL;
		session->waited = 1;
	}
	if (session->hJob != NULL) {
		CloseHandle(session->hJob);
		session->hJob = NULL;
	}
}

void btrcWinPipeRelease(BtrcWinPipeSession session) {
	if (session == NULL) { return; }
	btrcWinPipeClose(session);
	free(session);
}

/* -------------------------------------------------------------------------- */
/* BackgroundProcess                                                          */
/* -------------------------------------------------------------------------- */

typedef struct {
	int used;
	DWORD pid;
	HANDLE hProcess;
	HANDLE hJob;
} BtrcWinBgEntry;

static SRWLOCK btrcWinBgLock = SRWLOCK_INIT;
static BtrcWinBgEntry btrcWinBgTable[256];

static void winBgRegister(DWORD pid, HANDLE hProcess, HANDLE hJob) {
	AcquireSRWLockExclusive(&btrcWinBgLock);
	for (int i = 0; i < 256; i++) {
		if (!btrcWinBgTable[i].used) {
			btrcWinBgTable[i].used = 1;
			btrcWinBgTable[i].pid = pid;
			btrcWinBgTable[i].hProcess = hProcess;
			btrcWinBgTable[i].hJob = hJob;
			ReleaseSRWLockExclusive(&btrcWinBgLock);
			return;
		}
	}
	ReleaseSRWLockExclusive(&btrcWinBgLock);
	/* Table full: detach handles (child keeps running; reap falls back to OpenProcess). */
	if (hJob != NULL) { CloseHandle(hJob); }
	CloseHandle(hProcess);
}

int btrcWinBgStart(
    const char *executable,
    char **argv,
    int argc,
    const char *cwd,
    char **envOverrides,
    int envCount,
    char **envUnsets,
    int unsetCount,
    int stdoutMode,
    int stderrMode,
    int stdinMode,
    int *errorCodeOut) {
	if (errorCodeOut != NULL) { *errorCodeOut = 0; }
	wchar_t *appPath = winFindExecutableWide(executable, cwd, envOverrides, envCount, envUnsets, unsetCount);
	if (appPath == NULL) {
		if (errorCodeOut != NULL) { *errorCodeOut = 1; }
		return -1;
	}
	wchar_t *cmdLine = winBuildCommandLine(argv, argc);
	wchar_t *envBlock = winBuildEnvBlock(envOverrides, envCount, envUnsets, unsetCount, NULL, NULL);
	wchar_t *cwdW = (cwd != NULL && cwd[0] != '\0') ? winUtf8ToWide(cwd) : NULL;
	if (cmdLine == NULL || envBlock == NULL || (cwd != NULL && cwd[0] != '\0' && cwdW == NULL)) {
		free(appPath); free(cmdLine); free(envBlock); free(cwdW);
		if (errorCodeOut != NULL) { *errorCodeOut = 3; }
		return -1;
	}

	/* CommandOutput: 0=COLLECT, 1=STREAM, 2=COMBINE, 3=SUPPRESS. ChildStdin: 0=NULL, 1=INHERIT; bit 8 = killOnDrop. */
	int killOnDrop = (stdinMode & 256) != 0;
	int actualStdinMode = stdinMode & 0xFF;
	HANDLE hIn = NULL;
	HANDLE hOut = NULL;
	HANDLE hErr = NULL;
	int ownIn = 0, ownOut = 0, ownErr = 0;

	if (actualStdinMode == 0) {
		hIn = winOpenNul(0);
		ownIn = (hIn != NULL && hIn != INVALID_HANDLE_VALUE);
	} else {
		HANDLE cur = GetStdHandle(STD_INPUT_HANDLE);
		if (cur != NULL && cur != INVALID_HANDLE_VALUE &&
		    DuplicateHandle(GetCurrentProcess(), cur, GetCurrentProcess(), &hIn, 0, TRUE, DUPLICATE_SAME_ACCESS)) {
			ownIn = 1;
		}
	}
	if (stdoutMode == 3) {
		hOut = winOpenNul(1);
		ownOut = (hOut != NULL && hOut != INVALID_HANDLE_VALUE);
	} else {
		HANDLE cur = GetStdHandle(STD_OUTPUT_HANDLE);
		if (cur != NULL && cur != INVALID_HANDLE_VALUE &&
		    DuplicateHandle(GetCurrentProcess(), cur, GetCurrentProcess(), &hOut, 0, TRUE, DUPLICATE_SAME_ACCESS)) {
			ownOut = 1;
		}
	}
	if (stderrMode == 2) {
		hErr = hOut;
	} else if (stderrMode == 3) {
		hErr = winOpenNul(1);
		ownErr = (hErr != NULL && hErr != INVALID_HANDLE_VALUE);
	} else {
		HANDLE cur = GetStdHandle(STD_ERROR_HANDLE);
		if (cur != NULL && cur != INVALID_HANDLE_VALUE &&
		    DuplicateHandle(GetCurrentProcess(), cur, GetCurrentProcess(), &hErr, 0, TRUE, DUPLICATE_SAME_ACCESS)) {
			ownErr = 1;
		}
	}

	STARTUPINFOW si;
	memset(&si, 0, sizeof(si));
	si.cb = sizeof(si);
	si.dwFlags = STARTF_USESTDHANDLES;
	si.hStdInput = hIn;
	si.hStdOutput = hOut;
	si.hStdError = hErr;

	PROCESS_INFORMATION pi;
	memset(&pi, 0, sizeof(pi));
	DWORD flags = CREATE_UNICODE_ENVIRONMENT | CREATE_SUSPENDED | CREATE_NEW_PROCESS_GROUP;
	BOOL ok = CreateProcessW(appPath, cmdLine, NULL, NULL, TRUE, flags, envBlock, cwdW, &si, &pi);

	if (ownIn && hIn != NULL && hIn != INVALID_HANDLE_VALUE) { CloseHandle(hIn); }
	if (ownOut && hOut != NULL && hOut != INVALID_HANDLE_VALUE) { CloseHandle(hOut); }
	if (ownErr && hErr != NULL && hErr != INVALID_HANDLE_VALUE) { CloseHandle(hErr); }
	free(appPath); free(cmdLine); free(envBlock); free(cwdW);

	if (!ok) {
		if (errorCodeOut != NULL) { *errorCodeOut = 4; }
		return -1;
	}

	HANDLE job = killOnDrop ? winCreateKillJob() : CreateJobObjectW(NULL, NULL);
	if (job != NULL && !AssignProcessToJobObject(job, pi.hProcess)) {
		CloseHandle(job);
		job = NULL;
	}
	DWORD pid = pi.dwProcessId;
	winBgRegister(pid, pi.hProcess, job);
	ResumeThread(pi.hThread);
	CloseHandle(pi.hThread);
	return (int)pid;
}

int btrcWinBgReap(int childPid, int blocking, int *rawStatusOut) {
	if (childPid <= 0) { return -1; }
	HANDLE hProcess = NULL;
	int slot = -1;
	AcquireSRWLockExclusive(&btrcWinBgLock);
	for (int i = 0; i < 256; i++) {
		if (btrcWinBgTable[i].used && btrcWinBgTable[i].pid == (DWORD)childPid) {
			slot = i;
			hProcess = btrcWinBgTable[i].hProcess;
			break;
		}
	}
	ReleaseSRWLockExclusive(&btrcWinBgLock);

	int openedTemp = 0;
	if (hProcess == NULL) {
		hProcess = OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, FALSE, (DWORD)childPid);
		if (hProcess == NULL) {
			if (rawStatusOut != NULL) { *rawStatusOut = 0; }
			return 1;
		}
		openedTemp = 1;
	}
	DWORD res = WaitForSingleObject(hProcess, blocking ? INFINITE : 0);
	if (res == WAIT_TIMEOUT) {
		if (openedTemp) { CloseHandle(hProcess); }
		return 0;
	}
	if (res != WAIT_OBJECT_0) {
		if (openedTemp) { CloseHandle(hProcess); }
		return -1;
	}
	DWORD code = 0;
	if (!GetExitCodeProcess(hProcess, &code)) { code = 0; }
	if (rawStatusOut != NULL) { *rawStatusOut = (int)code; }
	if (openedTemp) {
		CloseHandle(hProcess);
	} else {
		AcquireSRWLockExclusive(&btrcWinBgLock);
		if (slot >= 0 && btrcWinBgTable[slot].used && btrcWinBgTable[slot].pid == (DWORD)childPid) {
			CloseHandle(btrcWinBgTable[slot].hProcess);
			if (btrcWinBgTable[slot].hJob != NULL) { CloseHandle(btrcWinBgTable[slot].hJob); }
			memset(&btrcWinBgTable[slot], 0, sizeof(btrcWinBgTable[slot]));
		}
		ReleaseSRWLockExclusive(&btrcWinBgLock);
	}
	return 1;
}

int btrcWinBgSignal(int childPid, int kind) {
	if (childPid <= 0) { return 0; }
	UINT exitCode = kind == 0 ? 143u : 137u;
	HANDLE hProcess = NULL;
	HANDLE hJob = NULL;
	AcquireSRWLockExclusive(&btrcWinBgLock);
	for (int i = 0; i < 256; i++) {
		if (btrcWinBgTable[i].used && btrcWinBgTable[i].pid == (DWORD)childPid) {
			hProcess = btrcWinBgTable[i].hProcess;
			hJob = btrcWinBgTable[i].hJob;
			break;
		}
	}
	ReleaseSRWLockExclusive(&btrcWinBgLock);
	if (hProcess != NULL) {
		if (kind != 0 && hJob != NULL) { (void)TerminateJobObject(hJob, exitCode); }
		return TerminateProcess(hProcess, exitCode) ? 1 : 0;
	}
	HANDLE temp = OpenProcess(PROCESS_TERMINATE, FALSE, (DWORD)childPid);
	if (temp == NULL) { return 0; }
	BOOL ok = TerminateProcess(temp, exitCode);
	CloseHandle(temp);
	return ok ? 1 : 0;
}

void btrcWinBgKillAndReap(int childPid) {
	if (childPid <= 0) { return; }
	(void)btrcWinBgSignal(childPid, 1);
	int raw = 0;
	(void)btrcWinBgReap(childPid, 1, &raw);
}
