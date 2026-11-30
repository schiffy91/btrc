/* Pure C11 SPIR-V 1.5 binary word stitcher for runtime GPU stage-chain fusion. */

#include "btrc_gpu_spirv_fuse.h"

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define BTRC_SPV_MAGIC 0x07230203u
#define BTRC_SPV_VERSION_1_5 0x00010500u

#define BTRC_SPV_OP_NOP 0u
#define BTRC_SPV_OP_NAME 5u
#define BTRC_SPV_OP_MEMBER_NAME 6u
#define BTRC_SPV_OP_EXT_INST_IMPORT 11u
#define BTRC_SPV_OP_EXT_INST 12u
#define BTRC_SPV_OP_MEMORY_MODEL 14u
#define BTRC_SPV_OP_ENTRY_POINT 15u
#define BTRC_SPV_OP_EXECUTION_MODE 16u
#define BTRC_SPV_OP_CAPABILITY 17u
#define BTRC_SPV_OP_TYPE_VOID 19u
#define BTRC_SPV_OP_TYPE_BOOL 20u
#define BTRC_SPV_OP_TYPE_INT 21u
#define BTRC_SPV_OP_TYPE_FLOAT 22u
#define BTRC_SPV_OP_TYPE_VECTOR 23u
#define BTRC_SPV_OP_TYPE_MATRIX 24u
#define BTRC_SPV_OP_TYPE_IMAGE 25u
#define BTRC_SPV_OP_TYPE_SAMPLER 26u
#define BTRC_SPV_OP_TYPE_SAMPLED_IMAGE 27u
#define BTRC_SPV_OP_TYPE_ARRAY 28u
#define BTRC_SPV_OP_TYPE_RUNTIME_ARRAY 29u
#define BTRC_SPV_OP_TYPE_STRUCT 30u
#define BTRC_SPV_OP_TYPE_POINTER 32u
#define BTRC_SPV_OP_TYPE_FUNCTION 33u
#define BTRC_SPV_OP_CONSTANT 43u
#define BTRC_SPV_OP_CONSTANT_NULL 46u
#define BTRC_SPV_OP_FUNCTION 54u
#define BTRC_SPV_OP_FUNCTION_PARAMETER 55u
#define BTRC_SPV_OP_FUNCTION_END 56u
#define BTRC_SPV_OP_FUNCTION_CALL 57u
#define BTRC_SPV_OP_VARIABLE 59u
#define BTRC_SPV_OP_LOAD 61u
#define BTRC_SPV_OP_DECORATE 71u
#define BTRC_SPV_OP_MEMBER_DECORATE 72u
#define BTRC_SPV_OP_LABEL 248u
#define BTRC_SPV_OP_RETURN 253u

#define BTRC_SPV_DECORATION_BUILTIN 11u
#define BTRC_SPV_DECORATION_BINDING 33u
#define BTRC_SPV_DECORATION_DESCRIPTOR_SET 34u

#define BTRC_SPV_EXEC_MODEL_GLCOMPUTE 5u
#define BTRC_SPV_EXEC_MODE_LOCAL_SIZE 17u
#define BTRC_SPV_STORAGE_INPUT 1u
#define BTRC_SPV_BUILTIN_GLOBAL_INVOCATION_ID 28u
#define BTRC_SPV_CAP_SHADER 1u

typedef struct BtrcSpvBuf {
    uint32_t* words;
    size_t count;
    size_t capacity;
    bool oom;
} BtrcSpvBuf;

typedef struct BtrcSpvTypeEntry {
    uint32_t opcode;
    uint32_t id;
    uint32_t nOps;
    uint32_t ops[16];
} BtrcSpvTypeEntry;

typedef struct BtrcSpvTypeTable {
    BtrcSpvTypeEntry* entries;
    size_t count;
    size_t capacity;
    bool oom;
} BtrcSpvTypeTable;

static void btrc_spv_fail(BtrcGpuError* error, BtrcGpuStatus status, const char* fmt, ...) {
    va_list args;
    if (error == NULL) { return; }
    error->status = status;
    va_start(args, fmt);
    vsnprintf(error->message, sizeof(error->message), fmt, args);
    va_end(args);
}

static void btrc_spv_push(BtrcSpvBuf* buf, uint32_t word) {
    if (buf->oom) { return; }
    if (buf->count == buf->capacity) {
        size_t next = buf->capacity == 0u ? 256u : buf->capacity * 2u;
        uint32_t* grown = (uint32_t*)realloc(buf->words, next * sizeof(uint32_t));
        if (grown == NULL) {
            buf->oom = true;
            return;
        }
        buf->words = grown;
        buf->capacity = next;
    }
    buf->words[buf->count++] = word;
}

static void btrc_spv_push_inst(BtrcSpvBuf* buf, uint32_t opcode, const uint32_t* operands, size_t nOperands) {
    size_t i;
    uint32_t wc = (uint32_t)(nOperands + 1u);
    btrc_spv_push(buf, (wc << 16u) | (opcode & 0xFFFFu));
    for (i = 0u; i < nOperands; ++i) {
        btrc_spv_push(buf, operands[i]);
    }
}

static void btrc_spv_push_string_words(BtrcSpvBuf* buf, const char* text) {
    size_t len = strlen(text);
    size_t total = len + 1u;
    size_t nWords = (total + 3u) / 4u;
    size_t w;
    for (w = 0u; w < nWords; ++w) {
        uint32_t word = 0u;
        size_t b;
        for (b = 0u; b < 4u; ++b) {
            size_t idx = w * 4u + b;
            uint32_t ch = idx < len ? (uint32_t)(unsigned char)text[idx] : 0u;
            word |= ch << (8u * b);
        }
        btrc_spv_push(buf, word);
    }
}

static size_t btrc_spv_string_word_count(const char* text) {
    return (strlen(text) + 4u) / 4u;
}

static bool btrc_spv_has_word(const BtrcSpvBuf* buf, uint32_t value) {
    size_t i;
    for (i = 0u; i < buf->count; ++i) {
        if (buf->words[i] == value) { return true; }
    }
    return false;
}

static bool btrc_spv_is_dedup_type(uint32_t op) {
    return op == BTRC_SPV_OP_TYPE_VOID ||
           op == BTRC_SPV_OP_TYPE_BOOL ||
           op == BTRC_SPV_OP_TYPE_INT ||
           op == BTRC_SPV_OP_TYPE_FLOAT ||
           op == BTRC_SPV_OP_TYPE_VECTOR ||
           op == BTRC_SPV_OP_TYPE_MATRIX ||
           op == BTRC_SPV_OP_TYPE_IMAGE ||
           op == BTRC_SPV_OP_TYPE_SAMPLER ||
           op == BTRC_SPV_OP_TYPE_SAMPLED_IMAGE ||
           op == BTRC_SPV_OP_TYPE_ARRAY ||
           op == BTRC_SPV_OP_TYPE_RUNTIME_ARRAY ||
           op == BTRC_SPV_OP_TYPE_POINTER ||
           op == BTRC_SPV_OP_TYPE_FUNCTION;
}

static uint32_t btrc_spv_intern_type(
    BtrcSpvTypeTable* table,
    BtrcSpvBuf* typesConsts,
    uint32_t* nextId,
    uint32_t opcode,
    const uint32_t* ops,
    uint32_t nOps) {
    size_t i;
    uint32_t id;
    uint32_t instOps[17];
    if (nOps <= 16u) {
        for (i = 0u; i < table->count; ++i) {
            if (table->entries[i].opcode == opcode &&
                table->entries[i].nOps == nOps &&
                (nOps == 0u || memcmp(table->entries[i].ops, ops, nOps * sizeof(uint32_t)) == 0)) {
                return table->entries[i].id;
            }
        }
    }
    id = (*nextId)++;
    instOps[0] = id;
    for (i = 0u; i < nOps && i < 16u; ++i) {
        instOps[i + 1u] = ops[i];
    }
    btrc_spv_push_inst(typesConsts, opcode, instOps, nOps + 1u);
    if (nOps <= 16u && !table->oom) {
        if (table->count == table->capacity) {
            size_t nextCap = table->capacity == 0u ? 64u : table->capacity * 2u;
            BtrcSpvTypeEntry* grown = (BtrcSpvTypeEntry*)realloc(table->entries, nextCap * sizeof(BtrcSpvTypeEntry));
            if (grown == NULL) {
                table->oom = true;
            } else {
                table->entries = grown;
                table->capacity = nextCap;
            }
        }
        if (!table->oom) {
            BtrcSpvTypeEntry* e = &table->entries[table->count++];
            e->opcode = opcode;
            e->id = id;
            e->nOps = nOps;
            if (nOps > 0u) { memcpy(e->ops, ops, nOps * sizeof(uint32_t)); }
        }
    }
    return id;
}

static bool btrc_spv_is_id_operand(uint32_t opcode, uint32_t opIndex, uint32_t wc, const uint32_t* inst) {
    switch (opcode) {
        case BTRC_SPV_OP_CAPABILITY:
        case BTRC_SPV_OP_MEMORY_MODEL:
        case BTRC_SPV_OP_NOP:
        case BTRC_SPV_OP_FUNCTION_END:
        case BTRC_SPV_OP_RETURN:
            return false;
        case BTRC_SPV_OP_EXT_INST_IMPORT:
        case BTRC_SPV_OP_EXECUTION_MODE:
        case BTRC_SPV_OP_NAME:
        case BTRC_SPV_OP_MEMBER_NAME:
        case BTRC_SPV_OP_DECORATE:
        case BTRC_SPV_OP_MEMBER_DECORATE:
        case BTRC_SPV_OP_TYPE_VOID:
        case BTRC_SPV_OP_TYPE_BOOL:
        case BTRC_SPV_OP_TYPE_INT:
        case BTRC_SPV_OP_TYPE_FLOAT:
        case BTRC_SPV_OP_TYPE_SAMPLER:
            return opIndex == 1u;
        case BTRC_SPV_OP_ENTRY_POINT:
            return opIndex == 2u;
        case BTRC_SPV_OP_TYPE_VECTOR:
        case BTRC_SPV_OP_TYPE_MATRIX:
        case BTRC_SPV_OP_TYPE_IMAGE:
        case BTRC_SPV_OP_TYPE_SAMPLED_IMAGE:
        case BTRC_SPV_OP_TYPE_RUNTIME_ARRAY:
        case 41u: /* OpConstantTrue */
        case 42u: /* OpConstantFalse */
        case BTRC_SPV_OP_CONSTANT:
        case BTRC_SPV_OP_CONSTANT_NULL:
        case 62u: /* OpStore */
            return opIndex == 1u || opIndex == 2u;
        case BTRC_SPV_OP_TYPE_ARRAY:
        case BTRC_SPV_OP_LOAD:
        case 81u: /* OpCompositeExtract */
        case 99u: /* OpImageFetch */
            return opIndex >= 1u && opIndex <= 3u;
        case BTRC_SPV_OP_TYPE_POINTER:
            return opIndex == 1u || opIndex == 3u;
        case BTRC_SPV_OP_VARIABLE:
        case BTRC_SPV_OP_FUNCTION:
            return opIndex == 1u || opIndex == 2u || opIndex == 4u;
        case BTRC_SPV_OP_EXT_INST:
            return opIndex == 1u || opIndex == 2u || opIndex == 3u || opIndex >= 5u;
        case 79u: /* OpVectorShuffle */
        case 82u: /* OpCompositeInsert */
            return opIndex >= 1u && opIndex <= 4u;
        case 247u: /* OpSelectionMerge */
            return opIndex == 1u;
        case 246u: /* OpLoopMerge */
            return opIndex == 1u || opIndex == 2u;
        case 87u: /* OpImageSampleImplicitLod */
        case 88u: /* OpImageSampleExplicitLod */
        case 95u: /* OpImageRead */
        case 98u: /* OpImageWrite */
            return opIndex <= 4u || opIndex > 5u;
        default:
            (void)wc;
            (void)inst;
            return opIndex >= 1u;
    }
}

static uint32_t btrc_spv_result_index(uint32_t op) {
    if (op == BTRC_SPV_OP_TYPE_VOID || op == BTRC_SPV_OP_TYPE_BOOL || op == BTRC_SPV_OP_TYPE_INT ||
        op == BTRC_SPV_OP_TYPE_FLOAT || op == BTRC_SPV_OP_TYPE_VECTOR || op == BTRC_SPV_OP_TYPE_MATRIX ||
        op == BTRC_SPV_OP_TYPE_IMAGE || op == BTRC_SPV_OP_TYPE_SAMPLER || op == BTRC_SPV_OP_TYPE_SAMPLED_IMAGE ||
        op == BTRC_SPV_OP_TYPE_ARRAY || op == BTRC_SPV_OP_TYPE_RUNTIME_ARRAY || op == BTRC_SPV_OP_TYPE_STRUCT ||
        op == BTRC_SPV_OP_TYPE_POINTER || op == BTRC_SPV_OP_TYPE_FUNCTION || op == BTRC_SPV_OP_LABEL) {
        return 1u;
    }
    if (op == BTRC_SPV_OP_CAPABILITY || op == BTRC_SPV_OP_MEMORY_MODEL || op == BTRC_SPV_OP_ENTRY_POINT ||
        op == BTRC_SPV_OP_EXECUTION_MODE || op == BTRC_SPV_OP_NAME || op == BTRC_SPV_OP_MEMBER_NAME ||
        op == BTRC_SPV_OP_DECORATE || op == BTRC_SPV_OP_MEMBER_DECORATE || op == BTRC_SPV_OP_FUNCTION_END ||
        op == BTRC_SPV_OP_RETURN || op == 254u /* OpReturnValue */ || op == 255u /* OpUnreachable */ ||
        op == 62u /* OpStore */ || op == 98u /* OpImageWrite */ || op == 246u /* OpLoopMerge */ ||
        op == 247u /* OpSelectionMerge */ || op == 249u /* OpBranch */ || op == 250u /* OpBranchConditional */ ||
        op == 251u /* OpSwitch */ || op == 252u /* OpKill */ || op == 224u /* OpControlBarrier */) {
        return 0u;
    }
    return 2u;
}

static const BtrcGpuShaderPayload* btrc_spv_find_payload(const BtrcGpuShaderDescriptor* stage) {
    uint32_t i;
    if (stage == NULL || stage->payloads == NULL) { return NULL; }
    for (i = 0u; i < stage->payloadCount; ++i) {
        if (stage->payloads[i].format == BTRC_GPU_PAYLOAD_SPIRV &&
            stage->payloads[i].data != NULL &&
            stage->payloads[i].size >= 20u &&
            (stage->payloads[i].size % 4u) == 0u) {
            return &stage->payloads[i];
        }
    }
    return NULL;
}

static uint32_t btrc_spv_map_id(uint32_t* idMap, uint32_t bound, uint32_t oldId, uint32_t* nextId) {
    if (oldId == 0u || oldId >= bound) { return oldId; }
    if (idMap[oldId] == 0u) {
        idMap[oldId] = (*nextId)++;
    }
    return idMap[oldId];
}

bool btrc_gpu_spirv_fuse(
    const BtrcGpuFusedDescriptor* descriptor,
    uint32_t** outWords,
    size_t* outWordCount,
    BtrcGpuError* error) {
    BtrcSpvBuf caps = {NULL, 0u, 0u, false};
    BtrcSpvBuf decorations = {NULL, 0u, 0u, false};
    BtrcSpvBuf typesConsts = {NULL, 0u, 0u, false};
    BtrcSpvBuf functions = {NULL, 0u, 0u, false};
    BtrcSpvBuf ifaceVars = {NULL, 0u, 0u, false};
    BtrcSpvBuf out = {NULL, 0u, 0u, false};
    BtrcSpvTypeTable typeTable = {NULL, 0u, 0u, false};
    uint32_t stageCallFnIds[BTRC_GPU_MAX_FUSED_STAGES];
    uint32_t stageRetTypes[BTRC_GPU_MAX_FUSED_STAGES];
    uint32_t nextId = 1u;
    uint32_t glslExtId = 0u;
    uint32_t s;
    uint32_t idVoid, idFnVoid, idU32, idVec3U32, idPtrInputVec3, idVarGid, idMainFn, idEntryLabel;
    size_t entryNameWords;
    uint32_t epWc;

    if (outWords == NULL || outWordCount == NULL) {
        btrc_spv_fail(error, BTRC_GPU_INVALID_ARGUMENT, "SPIR-V fusion requires non-null output pointers");
        return false;
    }
    *outWords = NULL;
    *outWordCount = 0u;
    if (descriptor == NULL || descriptor->stages == NULL ||
        descriptor->stageCount == 0u || descriptor->stageCount > BTRC_GPU_MAX_FUSED_STAGES) {
        btrc_spv_fail(error, BTRC_GPU_INVALID_ARGUMENT, "SPIR-V fusion requires 1..%u stages", (unsigned)BTRC_GPU_MAX_FUSED_STAGES);
        return false;
    }

    btrc_spv_push(&caps, BTRC_SPV_CAP_SHADER);
    glslExtId = nextId++;
    memset(stageCallFnIds, 0, sizeof(stageCallFnIds));
    memset(stageRetTypes, 0, sizeof(stageRetTypes));

    /* Pre-intern shared fused-kernel types and GlobalInvocationId builtin */
    idVoid = btrc_spv_intern_type(&typeTable, &typesConsts, &nextId, BTRC_SPV_OP_TYPE_VOID, NULL, 0u);
    {
        uint32_t ops[3];
        ops[0] = idVoid;
        idFnVoid = btrc_spv_intern_type(&typeTable, &typesConsts, &nextId, BTRC_SPV_OP_TYPE_FUNCTION, ops, 1u);
        ops[0] = 32u; ops[1] = 0u;
        idU32 = btrc_spv_intern_type(&typeTable, &typesConsts, &nextId, BTRC_SPV_OP_TYPE_INT, ops, 2u);
        ops[0] = idU32; ops[1] = 3u;
        idVec3U32 = btrc_spv_intern_type(&typeTable, &typesConsts, &nextId, BTRC_SPV_OP_TYPE_VECTOR, ops, 2u);
        ops[0] = BTRC_SPV_STORAGE_INPUT; ops[1] = idVec3U32;
        idPtrInputVec3 = btrc_spv_intern_type(&typeTable, &typesConsts, &nextId, BTRC_SPV_OP_TYPE_POINTER, ops, 2u);
        idVarGid = nextId++;
        ops[0] = idPtrInputVec3; ops[1] = idVarGid; ops[2] = BTRC_SPV_STORAGE_INPUT;
        btrc_spv_push_inst(&typesConsts, BTRC_SPV_OP_VARIABLE, ops, 3u);
        ops[0] = idVarGid; ops[1] = BTRC_SPV_DECORATION_BUILTIN; ops[2] = BTRC_SPV_BUILTIN_GLOBAL_INVOCATION_ID;
        btrc_spv_push_inst(&decorations, BTRC_SPV_OP_DECORATE, ops, 3u);
        btrc_spv_push(&ifaceVars, idVarGid);
    }

    for (s = 0u; s < descriptor->stageCount; ++s) {
        const BtrcGpuShaderDescriptor* stage = descriptor->stages[s];
        const BtrcGpuShaderPayload* payload = btrc_spv_find_payload(stage);
        const uint32_t* words;
        size_t nWords, pos;
        uint32_t bound;
        uint32_t* idMap = NULL;
        uint32_t stageGlslId = 0u;
        uint32_t stageWrapperId = 0u;
        uint32_t stageGidVarId = 0u;
        uint32_t stageRealFnOrigId = 0u;
        uint32_t stageRealRetOrigType = 0u;
        bool inFunction = false;
        bool skipFunction = false;

        if (payload == NULL) {
            btrc_spv_fail(error, BTRC_GPU_UNSUPPORTED, "stage %u ('%s') has no SPIR-V payload", (unsigned)s,
                stage != NULL && stage->name != NULL ? stage->name : "");
            goto cleanup_fail;
        }
        words = (const uint32_t*)payload->data;
        nWords = payload->size / 4u;
        if (nWords < 5u || words[0] != BTRC_SPV_MAGIC) {
            btrc_spv_fail(error, BTRC_GPU_INTERNAL, "stage %u has invalid SPIR-V header magic", (unsigned)s);
            goto cleanup_fail;
        }
        bound = words[3];
        if (bound == 0u || bound > 1048576u) {
            btrc_spv_fail(error, BTRC_GPU_INTERNAL, "stage %u has invalid SPIR-V ID bound", (unsigned)s);
            goto cleanup_fail;
        }
        idMap = (uint32_t*)calloc(bound, sizeof(uint32_t));
        if (idMap == NULL) {
            btrc_spv_fail(error, BTRC_GPU_OUT_OF_MEMORY, "out of memory allocating SPIR-V id map");
            goto cleanup_fail;
        }

        /* Pass 1: discover GLSL ext ID, wrapper entry point, GlobalInvocationId var, and real stage fn */
        pos = 5u;
        while (pos < nWords) {
            uint32_t header = words[pos];
            uint32_t wc = header >> 16u;
            uint32_t op = header & 0xFFFFu;
            if (wc == 0u || pos + wc > nWords) {
                free(idMap);
                btrc_spv_fail(error, BTRC_GPU_INTERNAL, "stage %u has truncated SPIR-V instruction", (unsigned)s);
                goto cleanup_fail;
            }
            if (op == BTRC_SPV_OP_EXT_INST_IMPORT && wc >= 3u) {
                stageGlslId = words[pos + 1u];
            } else if (op == BTRC_SPV_OP_ENTRY_POINT && wc >= 4u) {
                stageWrapperId = words[pos + 2u];
            } else if (op == BTRC_SPV_OP_DECORATE && wc == 4u &&
                       words[pos + 2u] == BTRC_SPV_DECORATION_BUILTIN &&
                       words[pos + 3u] == BTRC_SPV_BUILTIN_GLOBAL_INVOCATION_ID) {
                stageGidVarId = words[pos + 1u];
            }
            pos += wc;
        }

        /* Locate the real stage function called by stageWrapperId */
        pos = 5u;
        inFunction = false;
        while (pos < nWords) {
            uint32_t header = words[pos];
            uint32_t wc = header >> 16u;
            uint32_t op = header & 0xFFFFu;
            if (op == BTRC_SPV_OP_FUNCTION && wc >= 5u) {
                inFunction = (words[pos + 2u] == stageWrapperId);
            } else if (op == BTRC_SPV_OP_FUNCTION_END) {
                inFunction = false;
            } else if (inFunction && op == BTRC_SPV_OP_FUNCTION_CALL && wc >= 4u) {
                stageRealRetOrigType = words[pos + 1u];
                stageRealFnOrigId = words[pos + 3u];
            }
            pos += wc;
        }

        if (stageGlslId != 0u && stageGlslId < bound) { idMap[stageGlslId] = glslExtId; }
        if (stageGidVarId != 0u && stageGidVarId < bound) { idMap[stageGidVarId] = idVarGid; }

        /* Pass 2: process capabilities, types/constants/globals (with dedup), and functions */
        pos = 5u;
        inFunction = false;
        skipFunction = false;
        while (pos < nWords) {
            uint32_t header = words[pos];
            uint32_t wc = header >> 16u;
            uint32_t op = header & 0xFFFFu;
            uint32_t k;

            if (op == BTRC_SPV_OP_CAPABILITY && wc == 2u) {
                if (!btrc_spv_has_word(&caps, words[pos + 1u])) {
                    btrc_spv_push(&caps, words[pos + 1u]);
                }
                pos += wc;
                continue;
            }
            if (op == BTRC_SPV_OP_EXT_INST_IMPORT ||
                op == BTRC_SPV_OP_MEMORY_MODEL ||
                op == BTRC_SPV_OP_ENTRY_POINT ||
                op == BTRC_SPV_OP_EXECUTION_MODE ||
                op == BTRC_SPV_OP_NAME ||
                op == BTRC_SPV_OP_MEMBER_NAME) {
                pos += wc;
                continue;
            }
            if (op == BTRC_SPV_OP_DECORATE || op == BTRC_SPV_OP_MEMBER_DECORATE) {
                pos += wc;
                continue;
            }
            if (!inFunction && btrc_spv_is_dedup_type(op) && wc >= 2u && (wc - 2u) <= 16u) {
                uint32_t origId = words[pos + 1u];
                uint32_t canOps[16];
                uint32_t nCan = wc - 2u;
                for (k = 0u; k < nCan; ++k) {
                    uint32_t w = words[pos + 2u + k];
                    if (btrc_spv_is_id_operand(op, 2u + k, wc, &words[pos])) {
                        w = btrc_spv_map_id(idMap, bound, w, &nextId);
                    }
                    canOps[k] = w;
                }
                if (origId < bound) {
                    idMap[origId] = btrc_spv_intern_type(&typeTable, &typesConsts, &nextId, op, canOps, nCan);
                }
                pos += wc;
                continue;
            }
            if (!inFunction && op == BTRC_SPV_OP_VARIABLE && wc >= 4u && words[pos + 2u] == stageGidVarId) {
                pos += wc;
                continue;
            }
            if (op == BTRC_SPV_OP_FUNCTION && wc >= 5u) {
                inFunction = true;
                skipFunction = (stageRealFnOrigId != 0u && words[pos + 2u] == stageWrapperId);
            }
            if (skipFunction) {
                if (op == BTRC_SPV_OP_FUNCTION_END) {
                    inFunction = false;
                    skipFunction = false;
                }
                pos += wc;
                continue;
            }
            {
                BtrcSpvBuf* target = inFunction ? &functions : &typesConsts;
                uint32_t resIdx = btrc_spv_result_index(op);
                if (resIdx != 0u && resIdx < wc) {
                    uint32_t mappedRes = btrc_spv_map_id(idMap, bound, words[pos + resIdx], &nextId);
                    if (!inFunction && op == BTRC_SPV_OP_VARIABLE && !btrc_spv_has_word(&ifaceVars, mappedRes)) {
                        btrc_spv_push(&ifaceVars, mappedRes);
                    }
                }
                btrc_spv_push(target, header);
                for (k = 1u; k < wc; ++k) {
                    uint32_t w = words[pos + k];
                    if (btrc_spv_is_id_operand(op, k, wc, &words[pos])) {
                        w = btrc_spv_map_id(idMap, bound, w, &nextId);
                    }
                    btrc_spv_push(target, w);
                }
            }
            if (op == BTRC_SPV_OP_FUNCTION_END) {
                inFunction = false;
            }
            pos += wc;
        }

        /* Pass 3: emit decorations after all IDs in this stage are mapped */
        pos = 5u;
        while (pos < nWords) {
            uint32_t header = words[pos];
            uint32_t wc = header >> 16u;
            uint32_t op = header & 0xFFFFu;
            if (op == BTRC_SPV_OP_DECORATE || op == BTRC_SPV_OP_MEMBER_DECORATE) {
                uint32_t targetId = words[pos + 1u];
                if (targetId != stageGidVarId) {
                    uint32_t k;
                    uint32_t remappedBinding = 0u;
                    bool rewriteBinding = false;
                    if (op == BTRC_SPV_OP_DECORATE && wc == 4u && words[pos + 2u] == BTRC_SPV_DECORATION_BINDING) {
                        uint32_t origSlot = words[pos + 3u];
                        remappedBinding = origSlot == 0u ? (3u + s) : (descriptor->resourceBases[s] + (origSlot - 1u));
                        rewriteBinding = true;
                    }
                    btrc_spv_push(&decorations, header);
                    for (k = 1u; k < wc; ++k) {
                        uint32_t w = words[pos + k];
                        if (rewriteBinding && k == 3u) {
                            w = remappedBinding;
                        } else if (btrc_spv_is_id_operand(op, k, wc, &words[pos])) {
                            w = btrc_spv_map_id(idMap, bound, w, &nextId);
                        }
                        btrc_spv_push(&decorations, w);
                    }
                }
            }
            pos += wc;
        }

        if (stageRealFnOrigId != 0u && stageRealFnOrigId < bound) {
            stageCallFnIds[s] = idMap[stageRealFnOrigId];
            stageRetTypes[s] = stageRealRetOrigType < bound ? idMap[stageRealRetOrigType] : 0u;
        } else if (stageWrapperId != 0u && stageWrapperId < bound) {
            stageCallFnIds[s] = idMap[stageWrapperId];
            stageRetTypes[s] = idVoid;
        }
        free(idMap);
    }

    /* Emit fused entry point btrc_fused_main chaining stage 0 -> stage 1 -> ... */
    idMainFn = nextId++;
    idEntryLabel = nextId++;
    {
        uint32_t ops[4];
        uint32_t curVal = 0u;
        uint32_t curType = stageRetTypes[0];
        if (curType != 0u && curType != idVoid) {
            curVal = nextId++;
            ops[0] = curType;
            ops[1] = curVal;
            btrc_spv_push_inst(&typesConsts, BTRC_SPV_OP_CONSTANT_NULL, ops, 2u);
        }

        ops[0] = idVoid;
        ops[1] = idMainFn;
        ops[2] = 0u;
        ops[3] = idFnVoid;
        btrc_spv_push_inst(&functions, BTRC_SPV_OP_FUNCTION, ops, 4u);

        ops[0] = idEntryLabel;
        btrc_spv_push_inst(&functions, BTRC_SPV_OP_LABEL, ops, 1u);

        for (s = 0u; s < descriptor->stageCount; ++s) {
            if (stageCallFnIds[s] == 0u) { continue; }
            if (stageRetTypes[s] != 0u && stageRetTypes[s] != idVoid && curVal != 0u) {
                uint32_t nextVal = nextId++;
                ops[0] = stageRetTypes[s];
                ops[1] = nextVal;
                ops[2] = stageCallFnIds[s];
                ops[3] = curVal;
                btrc_spv_push_inst(&functions, BTRC_SPV_OP_FUNCTION_CALL, ops, 4u);
                curVal = nextVal;
            } else {
                uint32_t callRes = nextId++;
                ops[0] = idVoid;
                ops[1] = callRes;
                ops[2] = stageCallFnIds[s];
                btrc_spv_push_inst(&functions, BTRC_SPV_OP_FUNCTION_CALL, ops, 3u);
            }
        }

        btrc_spv_push_inst(&functions, BTRC_SPV_OP_RETURN, NULL, 0u);
        btrc_spv_push_inst(&functions, BTRC_SPV_OP_FUNCTION_END, NULL, 0u);
    }

    /* Assemble final SPIR-V 1.5 binary */
    btrc_spv_push(&out, BTRC_SPV_MAGIC);
    btrc_spv_push(&out, BTRC_SPV_VERSION_1_5);
    btrc_spv_push(&out, 0u);
    btrc_spv_push(&out, nextId);
    btrc_spv_push(&out, 0u);

    {
        size_t i;
        for (i = 0u; i < caps.count; ++i) {
            uint32_t op = caps.words[i];
            btrc_spv_push_inst(&out, BTRC_SPV_OP_CAPABILITY, &op, 1u);
        }
    }

    {
        size_t glslWords = btrc_spv_string_word_count("GLSL.std.450");
        btrc_spv_push(&out, ((uint32_t)(2u + glslWords) << 16u) | BTRC_SPV_OP_EXT_INST_IMPORT);
        btrc_spv_push(&out, glslExtId);
        btrc_spv_push_string_words(&out, "GLSL.std.450");
    }

    {
        uint32_t mm[2] = {0u, 1u};
        btrc_spv_push_inst(&out, BTRC_SPV_OP_MEMORY_MODEL, mm, 2u);
    }

    entryNameWords = btrc_spv_string_word_count("btrc_fused_main");
    epWc = (uint32_t)(3u + entryNameWords + ifaceVars.count);
    btrc_spv_push(&out, (epWc << 16u) | BTRC_SPV_OP_ENTRY_POINT);
    btrc_spv_push(&out, BTRC_SPV_EXEC_MODEL_GLCOMPUTE);
    btrc_spv_push(&out, idMainFn);
    btrc_spv_push_string_words(&out, "btrc_fused_main");
    {
        size_t iv;
        for (iv = 0u; iv < ifaceVars.count; ++iv) { btrc_spv_push(&out, ifaceVars.words[iv]); }
    }

    {
        uint32_t lx = descriptor->dispatchShape == BTRC_GPU_DISPATCH_PIXELS ? 8u : 64u;
        uint32_t ly = descriptor->dispatchShape == BTRC_GPU_DISPATCH_PIXELS ? 8u : 1u;
        uint32_t em[5] = {idMainFn, BTRC_SPV_EXEC_MODE_LOCAL_SIZE, lx, ly, 1u};
        btrc_spv_push_inst(&out, BTRC_SPV_OP_EXECUTION_MODE, em, 5u);
    }

    {
        size_t i;
        for (i = 0u; i < decorations.count; ++i) { btrc_spv_push(&out, decorations.words[i]); }
        for (i = 0u; i < typesConsts.count; ++i) { btrc_spv_push(&out, typesConsts.words[i]); }
        for (i = 0u; i < functions.count; ++i) { btrc_spv_push(&out, functions.words[i]); }
    }

    if (caps.oom || decorations.oom || typesConsts.oom || functions.oom || ifaceVars.oom || out.oom || typeTable.oom) {
        btrc_spv_fail(error, BTRC_GPU_OUT_OF_MEMORY, "out of memory while fusing SPIR-V stages");
        goto cleanup_fail;
    }

    free(caps.words);
    free(decorations.words);
    free(typesConsts.words);
    free(functions.words);
    free(ifaceVars.words);
    free(typeTable.entries);
    *outWords = out.words;
    *outWordCount = out.count;
    return true;

cleanup_fail:
    free(caps.words);
    free(decorations.words);
    free(typesConsts.words);
    free(functions.words);
    free(ifaceVars.words);
    free(out.words);
    free(typeTable.entries);
    return false;
}
