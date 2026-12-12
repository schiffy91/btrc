/* A test oracle for the DXBC emitter, built for Windows only.
 *
 *   FxcOracle compile <file.hlsl> <entry> <profile> <out.dxbc>
 *   FxcOracle disassemble <in.dxbc> <out.txt>
 *
 * `compile` writes the container Windows' own HLSL compiler produces, so
 * tests/unit/python/test_gpu_dxbc_emitter.py can check the container hash
 * btrc computes against the one fxc wrote. `disassemble` prints a container
 * btrc wrote in fxc's syntax, an independent decoding of every token.
 * d3dcompiler_47.dll ships with Windows; it is loaded at run time and used
 * by this oracle alone, never by programs btrc builds. Exit status 0 on
 * success, 1 when the compiler or disassembler refuses its input, 2 on a
 * usage or file error, 3 when the DLL is missing.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* ID3DBlob's vtable, declared here so the oracle needs no SDK header. */
typedef struct OracleBlob OracleBlob;
typedef struct OracleBlobTable {
    HRESULT(STDMETHODCALLTYPE* QueryInterface)(OracleBlob* self, const IID* iid, void** object);
    ULONG(STDMETHODCALLTYPE* AddRef)(OracleBlob* self);
    ULONG(STDMETHODCALLTYPE* Release)(OracleBlob* self);
    void*(STDMETHODCALLTYPE* GetBufferPointer)(OracleBlob* self);
    SIZE_T(STDMETHODCALLTYPE* GetBufferSize)(OracleBlob* self);
} OracleBlobTable;
struct OracleBlob {
    const OracleBlobTable* table;
};

typedef HRESULT(WINAPI* OracleCompile)(const void* source, SIZE_T size, const char* name, const void* defines, void* include,
                                       const char* entry, const char* profile, UINT flags1, UINT flags2, OracleBlob** code,
                                       OracleBlob** errors);
typedef HRESULT(WINAPI* OracleDisassemble)(const void* data, SIZE_T size, UINT flags, const char* comments, OracleBlob** text);

static char* oracle_read(const char* path, size_t* size) {
    FILE* file = fopen(path, "rb");
    if (file == NULL) { return NULL; }
    fseek(file, 0, SEEK_END);
    long length = ftell(file);
    fseek(file, 0, SEEK_SET);
    char* data = malloc((size_t)length + 1);
    if (data == NULL || fread(data, 1, (size_t)length, file) != (size_t)length) {
        fclose(file);
        free(data);
        return NULL;
    }
    fclose(file);
    data[length] = 0;
    *size = (size_t)length;
    return data;
}

static int oracle_write(const char* path, const void* data, size_t size) {
    FILE* file = fopen(path, "wb");
    if (file == NULL) { return 2; }
    size_t written = fwrite(data, 1, size, file);
    fclose(file);
    return written == size ? 0 : 2;
}

int main(int argc, char** argv) {
    HMODULE library = LoadLibraryW(L"d3dcompiler_47.dll");
    if (library == NULL) {
        printf("UNAVAILABLE d3dcompiler_47.dll\n");
        return 3;
    }
    FARPROC compileAddress = GetProcAddress(library, "D3DCompile");
    FARPROC disassembleAddress = GetProcAddress(library, "D3DDisassemble");
    OracleCompile compile = NULL;
    OracleDisassemble disassemble = NULL;
    memcpy(&compile, &compileAddress, sizeof compile);
    memcpy(&disassemble, &disassembleAddress, sizeof disassemble);
    if (compile == NULL || disassemble == NULL) {
        printf("UNAVAILABLE D3DCompile\n");
        return 3;
    }
    if (argc == 6 && strcmp(argv[1], "compile") == 0) {
        size_t size = 0;
        char* source = oracle_read(argv[2], &size);
        if (source == NULL) { return 2; }
        OracleBlob* code = NULL;
        OracleBlob* errors = NULL;
        HRESULT result = compile(source, size, argv[2], NULL, NULL, argv[3], argv[4], 0, 0, &code, &errors);
        free(source);
        if (errors != NULL) {
            printf("%.*s\n", (int)errors->table->GetBufferSize(errors), (const char*)errors->table->GetBufferPointer(errors));
            errors->table->Release(errors);
        }
        if (FAILED(result) || code == NULL) {
            printf("FAIL compile 0x%08lx\n", (unsigned long)result);
            return 1;
        }
        int status = oracle_write(argv[5], code->table->GetBufferPointer(code), code->table->GetBufferSize(code));
        code->table->Release(code);
        return status;
    }
    if (argc == 4 && strcmp(argv[1], "disassemble") == 0) {
        size_t size = 0;
        char* data = oracle_read(argv[2], &size);
        if (data == NULL) { return 2; }
        OracleBlob* text = NULL;
        HRESULT result = disassemble(data, size, 0, NULL, &text);
        free(data);
        if (FAILED(result) || text == NULL) {
            printf("FAIL disassemble 0x%08lx\n", (unsigned long)result);
            return 1;
        }
        /* The text ends with its terminating zero, which the file leaves out. */
        size_t length = text->table->GetBufferSize(text);
        const char* characters = text->table->GetBufferPointer(text);
        while (length > 0 && characters[length - 1] == 0) { length--; }
        int status = oracle_write(argv[3], characters, length);
        text->table->Release(text);
        return status;
    }
    fprintf(stderr, "usage: %s compile <file.hlsl> <entry> <profile> <out.dxbc> | disassemble <in.dxbc> <out.txt>\n", argv[0]);
    return 2;
}
