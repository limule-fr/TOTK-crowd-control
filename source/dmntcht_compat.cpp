// Small libnx IPC adapter for the Atmosphere dmnt:cht interface.
// Command IDs and payload layouts follow Atmosphere's public dmntcht.h API.
#include "dmntcht_compat.hpp"
#include <string.h>

namespace {
Service g_dmntcht_service{};
bool g_dmntcht_active = false;

constexpr u32 DmntCmd_HasCheatProcess = 65000;
constexpr u32 DmntCmd_GetCheatProcessMetadata = 65002;
constexpr u32 DmntCmd_ForceOpenCheatProcess = 65003;
constexpr u32 DmntCmd_ReadCheatProcessMemory = 65102;
constexpr u32 DmntCmd_WriteCheatProcessMemory = 65103;

struct DmntMemoryRequest {
    u64 address;
    u64 size;
};
static_assert(sizeof(DmntMemoryRequest) == 0x10, "dmnt memory request layout");
static_assert(sizeof(DmntCheatProcessMetadata) == 0x70, "dmnt metadata layout");

inline Result require_service() {
    return g_dmntcht_active ? 0 : MAKERESULT(Module_Libnx, LibnxError_NotInitialized);
}
}

extern "C" Result dmntchtInitialize(void) {
    if (g_dmntcht_active) return 0;
    Result rc = smGetService(&g_dmntcht_service, "dmnt:cht");
    if (R_SUCCEEDED(rc)) g_dmntcht_active = true;
    return rc;
}

extern "C" void dmntchtExit(void) {
    if (g_dmntcht_active) {
        serviceClose(&g_dmntcht_service);
        memset(&g_dmntcht_service, 0, sizeof(g_dmntcht_service));
        g_dmntcht_active = false;
    }
}

extern "C" Result dmntchtHasCheatProcess(bool *out) {
    if (!out) return MAKERESULT(Module_Libnx, LibnxError_BadInput);
    Result rc = require_service();
    if (R_FAILED(rc)) return rc;
    u8 value = 0;
    rc = serviceDispatchOut(&g_dmntcht_service, DmntCmd_HasCheatProcess, value);
    if (R_SUCCEEDED(rc)) *out = (value & 1) != 0;
    return rc;
}

extern "C" Result dmntchtGetCheatProcessMetadata(DmntCheatProcessMetadata *out_metadata) {
    if (!out_metadata) return MAKERESULT(Module_Libnx, LibnxError_BadInput);
    Result rc = require_service();
    if (R_FAILED(rc)) return rc;
    memset(out_metadata, 0, sizeof(*out_metadata));
    return serviceDispatchOut(&g_dmntcht_service, DmntCmd_GetCheatProcessMetadata, *out_metadata);
}

extern "C" Result dmntchtForceOpenCheatProcess(void) {
    Result rc = require_service();
    if (R_FAILED(rc)) return rc;
    return serviceDispatch(&g_dmntcht_service, DmntCmd_ForceOpenCheatProcess);
}

extern "C" Result dmntchtReadCheatProcessMemory(u64 address, void *buffer, size_t size) {
    if ((!buffer && size) || size == 0) return MAKERESULT(Module_Libnx, LibnxError_BadInput);
    Result rc = require_service();
    if (R_FAILED(rc)) return rc;
    const DmntMemoryRequest in = {address, static_cast<u64>(size)};
    return serviceDispatchIn(&g_dmntcht_service, DmntCmd_ReadCheatProcessMemory, in,
        .buffer_attrs = { SfBufferAttr_HipcMapAlias | SfBufferAttr_Out },
        .buffers = { { buffer, size } },
    );
}

extern "C" Result dmntchtWriteCheatProcessMemory(u64 address, const void *buffer, size_t size) {
    if ((!buffer && size) || size == 0) return MAKERESULT(Module_Libnx, LibnxError_BadInput);
    Result rc = require_service();
    if (R_FAILED(rc)) return rc;
    const DmntMemoryRequest in = {address, static_cast<u64>(size)};
    return serviceDispatchIn(&g_dmntcht_service, DmntCmd_WriteCheatProcessMemory, in,
        .buffer_attrs = { SfBufferAttr_HipcMapAlias | SfBufferAttr_In },
        .buffers = { { buffer, size } },
    );
}
