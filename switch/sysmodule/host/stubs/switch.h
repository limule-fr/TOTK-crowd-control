// FAUX en-tête libnx : sert uniquement à vérifier la syntaxe et la cohérence interne du code sur PC.
// Il reflète ce que je crois de l'API libnx 4.x ; il ne remplace PAS une vraie compilation avec devkitPro.
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <netinet/in.h>
typedef uint8_t u8; typedef uint32_t u32; typedef uint64_t u64; typedef int32_t s32; typedef u32 Result;
#define R_FAILED(r) ((r) != 0)
#define R_SUCCEEDED(r) ((r) == 0)
#define MAKERESULT(m, d) ((m) | ((d) << 9))
enum { Module_Libnx = 345, LibnxError_InitFail_SM = 2 };
enum AppletType { AppletType_None = 3 };
#define MAKEHOSVERSION(a, b, c) (((a) << 16) | ((b) << 8) | (c))
void hosversionSet(u32);
void diagAbortWithResult(Result);
Result smInitialize(); void smExit();
Result setsysInitialize(); void setsysExit();
typedef struct { u8 major, minor, micro; } SetSysFirmwareVersion;
Result setsysGetFirmwareVersion(SetSysFirmwareVersion *);
void svcSleepThread(int64_t);
u64 armGetSystemTick(); u64 armTicksToNs(u64);
typedef struct { u32 tcp_tx_buf_size, tcp_rx_buf_size, tcp_tx_buf_max_size, tcp_rx_buf_max_size, udp_tx_buf_size, udp_rx_buf_size, sb_efficiency, num_bsd_sessions; } SocketInitConfig;
const SocketInitConfig *socketGetDefaultInitConfig(); Result socketInitialize(const SocketInitConfig *);
enum { HidNpadButton_A = 1, HidNpadButton_B = 2, HidNpadButton_X = 4, HidNpadButton_Y = 8, HidNpadButton_StickL = 16, HidNpadButton_StickR = 32,
       HidNpadButton_L = 64, HidNpadButton_R = 128, HidNpadButton_ZL = 256, HidNpadButton_ZR = 512, HidNpadButton_Plus = 1024, HidNpadButton_Minus = 2048,
       HidNpadButton_Left = 4096, HidNpadButton_Up = 8192, HidNpadButton_Right = 16384, HidNpadButton_Down = 32768 };
enum { HidDeviceType_FullKey3 = 4 }; enum { HidNpadInterfaceType_Bluetooth = 1 };
typedef struct { s32 x, y; } HidAnalogStickState;
typedef struct { s32 battery_level; u32 flags; u64 buttons; HidAnalogStickState analog_stick_l, analog_stick_r; } HiddbgHdlsState;
typedef struct { u32 deviceType, npadInterfaceType, singleColorBody, singleColorButtons, colorLeftGrip, colorRightGrip; } HiddbgHdlsDeviceInfo;
typedef struct { u64 id; } HiddbgHdlsSessionId; typedef struct { u64 handle; } HiddbgHdlsHandle;
Result hiddbgInitialize(); Result hiddbgAttachHdlsWorkBuffer(HiddbgHdlsSessionId *, void *, size_t);
Result hiddbgAttachHdlsVirtualDevice(HiddbgHdlsHandle *, const HiddbgHdlsDeviceInfo *);
Result hiddbgDetachHdlsVirtualDevice(HiddbgHdlsHandle); Result hiddbgSetHdlsState(HiddbgHdlsHandle, const HiddbgHdlsState *);
