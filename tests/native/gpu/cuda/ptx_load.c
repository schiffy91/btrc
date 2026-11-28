/* Loads PTX files through the CUDA backend: `ptx_load FILE...`.
 *
 * Each file holds one PTX payload as the emitter wrote it. The program makes a
 * compute pipeline from it, which runs cuModuleLoadDataEx and
 * cuModuleGetFunction on the payload's one `.visible .entry`, and prints one
 * line per file: "ok NAME" or "rejected NAME: MESSAGE". It exits 1 when any
 * file was rejected and HARNESS_SKIP when the machine has no CUDA device.
 * With no files it only opens the device, which tells a caller whether the
 * test can run here.
 */
#include "harness.h"

static char* readFile(const char* path) {
    FILE* file = fopen(path, "rb");
    CHECK(file != NULL);
    CHECK(fseek(file, 0, SEEK_END) == 0);
    long size = ftell(file);
    CHECK(size >= 0);
    CHECK(fseek(file, 0, SEEK_SET) == 0);
    char* text = (char*)malloc((size_t)size + 1u);
    CHECK(text != NULL);
    CHECK(fread(text, 1u, (size_t)size, file) == (size_t)size);
    text[size] = '\0';
    fclose(file);
    return text;
}

/* The name after ".visible .entry ", copied into `entry`. */
static bool entryName(const char* text, char* entry, size_t capacity) {
    static const char marker[] = ".visible .entry ";
    const char* start = strstr(text, marker);
    if (start == NULL) { return false; }
    start += sizeof marker - 1u;
    size_t length = 0u;
    while (start[length] != '\0' && start[length] != '(' && length + 1u < capacity) {
        entry[length] = start[length];
        length++;
    }
    entry[length] = '\0';
    return start[length] == '(';
}

int main(int argc, char** argv) {
    BtrcGpuDevice* device = harnessOpen(0);
    if (harnessIsFake()) {
        printf("skip: the stand-in library does not compile PTX\n");
        harnessDriver()->device_close(device);
        return HARNESS_SKIP;
    }
    int rejected = 0;
    for (int index = 1; index < argc; index++) {
        char* text = readFile(argv[index]);
        char entry[256];
        if (!entryName(text, entry, sizeof entry)) {
            printf("rejected %s: no .visible .entry\n", argv[index]);
            rejected++;
            free(text);
            continue;
        }
        BtrcGpuShaderPayload payload = {BTRC_GPU_PAYLOAD_PTX, 0u, text, strlen(text) + 1u, entry};
        BtrcGpuShaderDescriptor shader = HARNESS_SHADER(argv[index], &payload, NULL, 0u);
        shader.uniformSize = 0u;
        BtrcGpuError error;
        BtrcGpuPipeline* pipeline = harnessDriver()->compute_pipeline_create(device, &shader, &error);
        if (pipeline == NULL) {
            printf("rejected %s: %s\n", argv[index], error.message);
            rejected++;
        } else {
            printf("ok %s\n", argv[index]);
            harnessDriver()->pipeline_destroy(pipeline);
        }
        free(text);
    }
    harnessDriver()->device_close(device);
    return rejected == 0 ? 0 : 1;
}
