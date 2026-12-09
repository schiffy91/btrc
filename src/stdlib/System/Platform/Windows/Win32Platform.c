#include "Win32Platform.h"

#include <limits.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>

typedef HINSTANCE (WINAPI *BtrcShellExecuteWFn)(HWND, LPCWSTR, LPCWSTR, LPCWSTR, LPCWSTR, INT);
typedef HRESULT (WINAPI *BtrcSHParseDisplayNameFn)(LPCWSTR, void*, void**, ULONG, ULONG*);
typedef HRESULT (WINAPI *BtrcSHOpenFolderAndSelectItemsFn)(const void*, UINT, const void* const*, DWORD);
typedef HRESULT (WINAPI *BtrcCoInitializeExFn)(LPVOID, DWORD);
typedef void (WINAPI *BtrcCoUninitializeFn)(void);
typedef void (WINAPI *BtrcCoTaskMemFreeFn)(LPVOID);

static wchar_t* btrcWinPlatformToWide(const char* utf8) {
	if (utf8 == NULL || utf8[0] == '\0') {
		return NULL;
	}
	int needed = MultiByteToWideChar(CP_UTF8, 0, utf8, -1, NULL, 0);
	if (needed <= 0) {
		return NULL;
	}
	wchar_t* wide = (wchar_t*)malloc((size_t)needed * sizeof(wchar_t));
	if (wide == NULL) {
		return NULL;
	}
	if (MultiByteToWideChar(CP_UTF8, 0, utf8, -1, wide, needed) <= 0) {
		free(wide);
		return NULL;
	}
	return wide;
}

int btrcPlatformCpuCount(void) {
	SYSTEM_INFO info;
	memset(&info, 0, sizeof(info));
	GetSystemInfo(&info);
	if (info.dwNumberOfProcessors > 0U && info.dwNumberOfProcessors <= (DWORD)INT_MAX) {
		return (int)info.dwNumberOfProcessors;
	}
	return 1;
}

uint64_t btrcPlatformTotalMemoryBytes(void) {
	MEMORYSTATUSEX status;
	memset(&status, 0, sizeof(status));
	status.dwLength = (DWORD)sizeof(status);
	if (GlobalMemoryStatusEx(&status) != 0) {
		return (uint64_t)status.ullTotalPhys;
	}
	return 0ULL;
}

bool btrcPlatformOpenPath(const char* path) {
	wchar_t* wide = btrcWinPlatformToWide(path);
	if (wide == NULL) {
		return false;
	}
	if (GetFileAttributesW(wide) == INVALID_FILE_ATTRIBUTES) {
		free(wide);
		return false;
	}
	HMODULE shell = LoadLibraryW(L"shell32.dll");
	if (shell == NULL) {
		free(wide);
		return false;
	}
	FARPROC sym = GetProcAddress(shell, "ShellExecuteW");
	bool ok = false;
	if (sym != NULL) {
		BtrcShellExecuteWFn shellExec = NULL;
		memcpy(&shellExec, &sym, sizeof(shellExec));
		HINSTANCE res = shellExec(NULL, L"open", wide, NULL, NULL, SW_SHOWNORMAL);
		ok = ((INT_PTR)res) > 32;
	}
	FreeLibrary(shell);
	free(wide);
	return ok;
}

bool btrcPlatformRevealPath(const char* path) {
	wchar_t* wide = btrcWinPlatformToWide(path);
	if (wide == NULL) {
		return false;
	}
	DWORD fullLen = GetFullPathNameW(wide, 0, NULL, NULL);
	if (fullLen == 0U) {
		free(wide);
		return false;
	}
	wchar_t* full = (wchar_t*)malloc(((size_t)fullLen + 1U) * sizeof(wchar_t));
	if (full == NULL) {
		free(wide);
		return false;
	}
	if (GetFullPathNameW(wide, fullLen + 1U, full, NULL) == 0U || GetFileAttributesW(full) == INVALID_FILE_ATTRIBUTES) {
		free(full);
		free(wide);
		return false;
	}
	free(wide);

	HMODULE ole = LoadLibraryW(L"ole32.dll");
	HMODULE shell = LoadLibraryW(L"shell32.dll");
	if (ole == NULL || shell == NULL) {
		if (shell != NULL) { FreeLibrary(shell); }
		if (ole != NULL) { FreeLibrary(ole); }
		free(full);
		return false;
	}

	FARPROC coInitSym = GetProcAddress(ole, "CoInitializeEx");
	FARPROC coUninitSym = GetProcAddress(ole, "CoUninitialize");
	FARPROC coFreeSym = GetProcAddress(ole, "CoTaskMemFree");
	FARPROC parseSym = GetProcAddress(shell, "SHParseDisplayName");
	FARPROC selectSym = GetProcAddress(shell, "SHOpenFolderAndSelectItems");

	bool ok = false;
	if (coInitSym != NULL && coUninitSym != NULL && coFreeSym != NULL && parseSym != NULL && selectSym != NULL) {
		BtrcCoInitializeExFn coInitFn = NULL;
		BtrcCoUninitializeFn coUninitFn = NULL;
		BtrcCoTaskMemFreeFn coFreeFn = NULL;
		BtrcSHParseDisplayNameFn parseFn = NULL;
		BtrcSHOpenFolderAndSelectItemsFn selectFn = NULL;
		memcpy(&coInitFn, &coInitSym, sizeof(coInitFn));
		memcpy(&coUninitFn, &coUninitSym, sizeof(coUninitFn));
		memcpy(&coFreeFn, &coFreeSym, sizeof(coFreeFn));
		memcpy(&parseFn, &parseSym, sizeof(parseFn));
		memcpy(&selectFn, &selectSym, sizeof(selectFn));

		HRESULT comHr = coInitFn(NULL, 0x2U | 0x4U); /* COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE */
		bool needUninit = SUCCEEDED(comHr);
		void* pidl = NULL;
		if (SUCCEEDED(parseFn(full, NULL, &pidl, 0UL, NULL)) && pidl != NULL) {
			ok = SUCCEEDED(selectFn(pidl, 0U, NULL, 0UL));
			coFreeFn(pidl);
		}
		if (needUninit) {
			coUninitFn();
		}
	}

	FreeLibrary(shell);
	FreeLibrary(ole);
	free(full);
	return ok;
}
