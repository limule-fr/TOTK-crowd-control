// Backend libnx : mémoire du jeu via le service Atmosphère dmnt:cht, manette virtuelle via hid:dbg.
// Écrit pour libnx 4.x (devkitA64 récent). Voir README.md si un nom d'API diffère sur votre version.
#pragma once
#include <switch.h>
#include <string.h>
#include "protocol.hpp"
#include "dmntcht_compat.hpp"

namespace sw_detail {
// Les noms des champs de HiddbgHdlsState ont changé entre versions de libnx : on prend celui qui existe.
template <class S> static auto set_battery(S &s, int) -> decltype(s.battery_level = 4, void()) { s.battery_level = 4; }
template <class S> static auto set_battery(S &s, long) -> decltype(s.batteryCharge = 4, void()) { s.batteryCharge = 4; }
template <class S> static auto set_left(S &s, int, int32_t x, int32_t y) -> decltype(s.analog_stick_l.x = x, void()) { s.analog_stick_l.x = x; s.analog_stick_l.y = y; }
template <class S> static auto set_left(S &s, long, int32_t x, int32_t y) -> decltype(s.joysticks[0].dx = x, void()) { s.joysticks[0].dx = x; s.joysticks[0].dy = y; }
template <class S> static auto set_right(S &s, int, int32_t x, int32_t y) -> decltype(s.analog_stick_r.x = x, void()) { s.analog_stick_r.x = x; s.analog_stick_r.y = y; }
template <class S> static auto set_right(S &s, long, int32_t x, int32_t y) -> decltype(s.joysticks[1].dx = x, void()) { s.joysticks[1].dx = x; s.joysticks[1].dy = y; }

static inline u64 to_hid(uint64_t m) {
    u64 r = 0;
    if (m & cc::btn::A) r |= HidNpadButton_A;
    if (m & cc::btn::B) r |= HidNpadButton_B;
    if (m & cc::btn::X) r |= HidNpadButton_X;
    if (m & cc::btn::Y) r |= HidNpadButton_Y;
    if (m & cc::btn::LSTICK) r |= HidNpadButton_StickL;
    if (m & cc::btn::RSTICK) r |= HidNpadButton_StickR;
    if (m & cc::btn::L) r |= HidNpadButton_L;
    if (m & cc::btn::R) r |= HidNpadButton_R;
    if (m & cc::btn::ZL) r |= HidNpadButton_ZL;
    if (m & cc::btn::ZR) r |= HidNpadButton_ZR;
    if (m & cc::btn::PLUS) r |= HidNpadButton_Plus;
    if (m & cc::btn::MINUS) r |= HidNpadButton_Minus;
    if (m & cc::btn::DLEFT) r |= HidNpadButton_Left;
    if (m & cc::btn::DUP) r |= HidNpadButton_Up;
    if (m & cc::btn::DRIGHT) r |= HidNpadButton_Right;
    if (m & cc::btn::DDOWN) r |= HidNpadButton_Down;
    return r;
}
alignas(0x1000) static u8 g_hdls_buffer[0x1000];
}  // namespace sw_detail

class SwitchBackend : public cc::Backend {
public:
    ~SwitchBackend() override {
        pad_detach();
        if (hdls_ok_) {
            hiddbgReleaseHdlsWorkBuffer(session_);
            hdls_ok_ = false;
        }
        if (hid_initialized_) {
            hiddbgExit();
            hid_initialized_ = false;
        }
        if (dmnt_ok_) {
            dmntchtExit();
            dmnt_ok_ = false;
        }
    }

    cc::Proc refresh(cc::ProcessInfo &o) override {
        if (!dmnt_ok_) dmnt_ok_ = R_SUCCEEDED(dmntchtInitialize());
        if (!dmnt_ok_) return cc::Proc::Error;
        bool has = false;
        if (R_FAILED(dmntchtHasCheatProcess(&has))) return cc::Proc::Error;
        if (!has && R_FAILED(dmntchtForceOpenCheatProcess())) return cc::Proc::Absent;   // aucun jeu lancé
        DmntCheatProcessMetadata md;
        memset(&md, 0, sizeof md);
        if (R_FAILED(dmntchtGetCheatProcessMetadata(&md))) return cc::Proc::Absent;
        o = cc::ProcessInfo();
        o.attached = true;
        o.pid = md.process_id;
        o.title_id = md.title_id;
        o.main.base = md.main_nso_extents.base;
        o.main.size = md.main_nso_extents.size;
        o.heap.base = md.heap_extents.base;
        o.heap.size = md.heap_extents.size;
        o.alias.base = md.alias_extents.base;
        o.alias.size = md.alias_extents.size;
        o.aslr.base = md.address_space_extents.base;
        o.aslr.size = md.address_space_extents.size;
        memcpy(o.build_id, md.main_nso_build_id, sizeof o.build_id);
        return cc::Proc::Attached;
    }

    bool read(uint64_t addr, void *buf, size_t n) override {
        return dmnt_ok_ && R_SUCCEEDED(dmntchtReadCheatProcessMemory(addr, buf, n));
    }
    bool write(uint64_t addr, const void *buf, size_t n) override {
        return dmnt_ok_ && R_SUCCEEDED(dmntchtWriteCheatProcessMemory(addr, buf, n));
    }

    bool pad_set(uint64_t buttons, int32_t lx, int32_t ly, int32_t rx, int32_t ry) override {
        bool neutral = buttons == 0 && lx == 0 && ly == 0 && rx == 0 && ry == 0;
        if (!attached_) {
            if (neutral) return true;                                   // rien à faire, on ne crée pas de manette pour rien
            if (!attach()) return false;
        }
        HiddbgHdlsState st;
        memset(&st, 0, sizeof st);
        sw_detail::set_battery(st, 0);
        st.flags = 1; // contrôleur alimenté
        st.buttons = sw_detail::to_hid(buttons);
        sw_detail::set_left(st, 0, lx, ly);
        sw_detail::set_right(st, 0, rx, ry);
        return R_SUCCEEDED(hiddbgSetHdlsState(handle_, &st));
    }

    void pad_detach() override {
        if (attached_) { hiddbgDetachHdlsVirtualDevice(handle_); attached_ = false; }
    }

    uint64_t now_ms() override { return armTicksToNs(armGetSystemTick()) / 1000000ull; }

private:
    bool dmnt_ok_ = false, hid_initialized_ = false, hdls_ok_ = false, attached_ = false;
    HiddbgHdlsSessionId session_;
    HiddbgHdlsHandle handle_;

    bool attach() {
        if (!hid_initialized_) {
            if (R_FAILED(hiddbgInitialize())) return false;
            hid_initialized_ = true;
        }
        if (!hdls_ok_) {
            if (R_FAILED(hiddbgAttachHdlsWorkBuffer(&session_, sw_detail::g_hdls_buffer, sizeof sw_detail::g_hdls_buffer))) return false;
            hdls_ok_ = true;
        }
        HiddbgHdlsDeviceInfo info;
        memset(&info, 0, sizeof info);
        info.deviceType = HidDeviceType_FullKey3;                        // Pro Controller
        info.npadInterfaceType = HidNpadInterfaceType_Bluetooth;
        info.singleColorBody = 0xFFFFFFFFu;
        info.singleColorButtons = 0xFF000000u;
        info.colorLeftGrip = 0xFF2DCCB4u;
        info.colorRightGrip = 0xFF2DCCB4u;
        if (R_FAILED(hiddbgAttachHdlsVirtualDevice(&handle_, &info))) return false;
        attached_ = true;
        return true;
    }
};
