/* Finding the Windows App Runtime and bootstrapping it into an unpackaged
 * process (WinUIPrivate.h). The bootstrapper,
 * Microsoft.WindowsAppRuntime.Bootstrap.dll, is loaded at run time from
 * beside this module, beside the program, or from an installed runtime
 * package, and asked through MddBootstrapInitialize2 for the newest runtime
 * this toolkit can use. Nothing of the Windows App SDK is linked. */
#include "../../Shim/ShimBuiltinNames.h"
#include "WinUIPrivate.h"
#include <appmodel.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* DesktopWindowXamlSource arrived in 1.4; 1.8 is the newest this toolkit
 * knows. Newer runtimes keep these interfaces, and the probe checks each
 * one against the runtime's metadata before the toolkit starts. */
#define BTRC_XAML_MINOR_NEWEST 8u
#define BTRC_XAML_MINOR_OLDEST 4u
/* Microsoft's publisher ID, the suffix of every runtime package family. */
#define BTRC_XAML_PUBLISHER L"8wekyb3d8bbwe"
#define BTRC_XAML_BOOTSTRAPPER L"Microsoft.WindowsAppRuntime.Bootstrap.dll"

typedef union BtrcXamlPackageVersion {
	UINT64 version;
	struct { UINT16 revision, build, minor, major; } parts;
} BtrcXamlPackageVersion;
typedef HRESULT(WINAPI* BtrcMddBootstrapInitialize2Fn)(UINT32 majorMinorVersion, PCWSTR versionTag, BtrcXamlPackageVersion minVersion, INT32 options);
typedef void(WINAPI* BtrcMddBootstrapShutdownFn)(void);

static HMODULE bootstrapper;
static bool bootstrapped;

/* The architecture as package full names spell it. */
static const wchar_t* processArchitecture(void) {
#if defined(_M_ARM64) || defined(__aarch64__)
	return L"arm64";
#elif defined(_M_X64) || defined(__x86_64__)
	return L"x64";
#else
	return L"x86";
#endif
}

/* The directory of this module, with its trailing separator. */
static bool moduleDirectory(wchar_t* directory, size_t size) {
	HMODULE self = NULL;
	if (!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT, (LPCWSTR)(const void*)&bootstrapper, &self)) { return false; }
	DWORD length = GetModuleFileNameW(self, directory, (DWORD)size);
	if (length == 0u || length >= size) { return false; }
	wchar_t* slash = wcsrchr(directory, L'\\');
	if (slash == NULL) { return false; }
	slash[1] = L'\0';
	return true;
}

static HMODULE loadFrom(const wchar_t* directory) {
	wchar_t path[MAX_PATH];
	if (_snwprintf(path, MAX_PATH, L"%ls%ls", directory, BTRC_XAML_BOOTSTRAPPER) < 0) { return NULL; }
	if (GetFileAttributesW(path) == INVALID_FILE_ATTRIBUTES) { return NULL; }
	return LoadLibraryExW(path, NULL, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
}

/* The bootstrapper of an installed runtime 1.minor for this architecture. */
static HMODULE loadInstalled(unsigned int minor) {
	wchar_t family[96];
	if (_snwprintf(family, 96, L"Microsoft.WindowsAppRuntime.1.%u_%ls", minor, BTRC_XAML_PUBLISHER) < 0) { return NULL; }
	UINT32 count = 0u;
	UINT32 length = 0u;
	if (GetPackagesByPackageFamily(family, &count, NULL, &length, NULL) != ERROR_INSUFFICIENT_BUFFER || count == 0u) { return NULL; }
	PWSTR* names = calloc(count, sizeof *names);
	WCHAR* buffer = calloc(length, sizeof *buffer);
	HMODULE module = NULL;
	if (names != NULL && buffer != NULL && GetPackagesByPackageFamily(family, &count, names, &length, buffer) == ERROR_SUCCESS) {
		for (UINT32 index = 0u; index < count && module == NULL; index++) {
			wchar_t part[16];
			if (_snwprintf(part, 16, L"_%ls_", processArchitecture()) < 0 || wcsstr(names[index], part) == NULL) { continue; }
			wchar_t directory[MAX_PATH];
			UINT32 size = MAX_PATH - 2u;
			if (GetPackagePathByFullName(names[index], &size, directory) != ERROR_SUCCESS) { continue; }
			wcscat(directory, L"\\");
			module = loadFrom(directory);
		}
	}
	free(names);
	free(buffer);
	return module;
}

/* Asks the bootstrapper for each runtime from the newest; the last failure
 * goes in `reason`. */
static bool initialize(HMODULE module, unsigned int newest, unsigned int oldest, char* reason, size_t size) {
	union { FARPROC procedure; BtrcMddBootstrapInitialize2Fn function; } entry;
	entry.procedure = GetProcAddress(module, "MddBootstrapInitialize2");
	if (entry.function == NULL) { (void)snprintf(reason, size, "%ls has no MddBootstrapInitialize2", BTRC_XAML_BOOTSTRAPPER); return false; }
	for (unsigned int minor = newest; minor + 1u > oldest; minor--) {
		BtrcXamlPackageVersion any = {0u};
		HRESULT result = entry.function(0x00010000u | minor, L"", any, 0);
		if (SUCCEEDED(result)) { return true; }
		(void)snprintf(reason, size, "MddBootstrapInitialize2 found no Windows App Runtime 1.%u to 1.%u (0x%08lx)", oldest, newest, (unsigned long)result);
	}
	return false;
}

bool btrcXamlBootstrap(char* reason, size_t size) {
	if (bootstrapped) { return true; }
	unsigned long build = btrcWinBuild();
	if (build != 0ul && build < 17763ul) { (void)snprintf(reason, size, "WinUI 3 needs Windows 10 1809 (build 17763) or later; this is build %lu", build); return false; }
	wchar_t directory[MAX_PATH];
	HMODULE module = moduleDirectory(directory, MAX_PATH) ? loadFrom(directory) : NULL;
	/* The guard tells the stdlib dependency audit this load is Windows'
	 * (tests/stdlib-dependencies.toml, feature-loads). */
#if defined(_WIN32)
	if (module == NULL) { module = LoadLibraryExW(L"Microsoft.WindowsAppRuntime.Bootstrap.dll", NULL, LOAD_LIBRARY_SEARCH_APPLICATION_DIR); }
#endif
	if (module != NULL) {
		if (!initialize(module, BTRC_XAML_MINOR_NEWEST, BTRC_XAML_MINOR_OLDEST, reason, size)) { FreeLibrary(module); return false; }
		bootstrapper = module;
		bootstrapped = true;
		return true;
	}
	for (unsigned int minor = BTRC_XAML_MINOR_NEWEST; minor + 1u > BTRC_XAML_MINOR_OLDEST; minor--) {
		module = loadInstalled(minor);
		if (module == NULL) { continue; }
		if (initialize(module, minor, minor, reason, size)) {
			bootstrapper = module;
			bootstrapped = true;
			return true;
		}
		FreeLibrary(module);
		return false;
	}
	(void)snprintf(reason, size,
	               "the Windows App Runtime is not installed: no %ls beside the program and no package Microsoft.WindowsAppRuntime.1.%u to 1.%u (%ls) with one",
	               BTRC_XAML_BOOTSTRAPPER, BTRC_XAML_MINOR_OLDEST, BTRC_XAML_MINOR_NEWEST, processArchitecture());
	return false;
}

void btrcXamlBootstrapShutdown(void) {
	if (!bootstrapped) { return; }
	union { FARPROC procedure; BtrcMddBootstrapShutdownFn function; } entry;
	entry.procedure = GetProcAddress(bootstrapper, "MddBootstrapShutdown");
	if (entry.function != NULL) { entry.function(); }
	bootstrapped = false;
}
