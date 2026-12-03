// Faux backend pour tester le noyau sur PC.
#pragma once
#include <chrono>
#include <map>
#include <string>
#include <vector>
#include "../source/protocol.hpp"

namespace cc {

static const uint64_t MOCK_MAIN = 0x8004000000ull, MOCK_HEAP = 0x8800000000ull, MOCK_ASLR = 0x8000000000ull;

class MockBackend : public Backend {
public:
    bool real_clock = false;
    uint64_t clock = 1000;
    bool attached = true, service_error = false;
    uint64_t pid = 100, title = 0x0100F2C0115B6000ull;
    uint8_t build[8] = {0x27, 0x71, 0x78, 0xB7, 0xDB, 0xA1, 0xB6, 0xD4};
    std::map<uint64_t, uint8_t> mem;
    std::vector<std::string> padlog;
    uint64_t pad_buttons = 0;
    int32_t pad_l[2] = {0, 0}, pad_r[2] = {0, 0};
    int detaches = 0;
    std::vector<std::string> logs;

    Proc refresh(ProcessInfo &o) override {
        if (service_error) return Proc::Error;
        if (!attached) return Proc::Absent;
        o = ProcessInfo();
        o.attached = true; o.pid = pid; o.title_id = title;
        o.main = {MOCK_MAIN, 0x4000000}; o.heap = {MOCK_HEAP, 0x1000000}; o.aslr = {MOCK_ASLR, 0x1000000000ull};
        memcpy(o.build_id, build, 8);
        return Proc::Attached;
    }
    bool read(uint64_t a, void *buf, size_t n) override {
        if (!attached || a < MOCK_ASLR || a + n > MOCK_ASLR + 0x1000000000ull) return false;
        for (size_t i = 0; i < n; ++i) { auto it = mem.find(a + i); ((uint8_t *)buf)[i] = it == mem.end() ? 0 : it->second; }
        return true;
    }
    bool write(uint64_t a, const void *buf, size_t n) override {
        if (!attached || a < MOCK_ASLR || a + n > MOCK_ASLR + 0x1000000000ull) return false;
        for (size_t i = 0; i < n; ++i) mem[a + i] = ((const uint8_t *)buf)[i];
        return true;
    }
    bool pad_set(uint64_t b, int32_t lx, int32_t ly, int32_t rx, int32_t ry) override {
        pad_buttons = b; pad_l[0] = lx; pad_l[1] = ly; pad_r[0] = rx; pad_r[1] = ry;
        char s[96];
        snprintf(s, sizeof s, "B=%llX L=%d,%d R=%d,%d", (unsigned long long)b, lx, ly, rx, ry);
        padlog.push_back(s);
        return true;
    }
    void pad_detach() override { ++detaches; }
    uint64_t now_ms() override {
        if (!real_clock) return clock;
        using namespace std::chrono;
        return (uint64_t)duration_cast<milliseconds>(steady_clock::now().time_since_epoch()).count();
    }
    void log(const char *m) override { logs.push_back(m); }

    // utilitaires de test
    void set32(uint64_t a, uint32_t v) { write(a, &v, 4); }
    void set64(uint64_t a, uint64_t v) { write(a, &v, 8); }
    void setf(uint64_t a, float v) { write(a, &v, 4); }
    uint32_t get32(uint64_t a) { uint32_t v = 0; read(a, &v, 4); return v; }
    float getf(uint64_t a) { float v = 0; read(a, &v, 4); return v; }
    // Construit une chaîne de pointeurs qui aboutit à `target` (même sémantique que pointerAll).
    void build_chain(const std::vector<uint64_t> &c, uint64_t target) {
        size_t n = c.size();
        std::vector<uint64_t> v(n);
        for (size_t i = 1; i + 1 < n; ++i) v[i] = MOCK_HEAP + 0x10000 * i;
        v[n - 1] = target - c[n - 1];
        set64(MOCK_MAIN + c[0], v[1 < n - 1 ? 1 : n - 1]);
        for (size_t i = 1; i + 1 < n; ++i) set64(v[i] + c[i], v[i + 1]);
    }
};

}  // namespace cc
