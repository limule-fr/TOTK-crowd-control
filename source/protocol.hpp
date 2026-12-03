// TOTK Crowd Control — noyau du sysmodule : protocole, manette, journal de patchs, filtres.
// Aucune dépendance à libnx : ce fichier est compilé et testé sur PC (voir host/).
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

namespace cc {

static const char *const VERSION = "0.2.2";

enum : size_t { MAX_PEEK = 0x1000, MAX_POKE = 0x100, MAX_JOURNAL = 64, MAX_FILTERS = 4,
                MAX_CHANNELS = 4, MAX_STEPS = 256, MAX_CHAIN = 12 };
enum : uint64_t { MAX_WAIT_MS = 10000, MAX_SEQ_MS = 30000, MAX_HOLD_MS = 20000, FAILSAFE_MS = 30000,
                  CLIENT_IDLE_MS = 20000, MAX_TTL_MS = 3600000, DEFAULT_CLICK_MS = 70,
                  REFRESH_MS = 1000, CHAIN_CACHE_MS = 2000 };

namespace btn {
enum : uint64_t { A = 1ull << 0, B = 1ull << 1, X = 1ull << 2, Y = 1ull << 3, LSTICK = 1ull << 4,
                  RSTICK = 1ull << 5, L = 1ull << 6, R = 1ull << 7, ZL = 1ull << 8, ZR = 1ull << 9,
                  PLUS = 1ull << 10, MINUS = 1ull << 11, DLEFT = 1ull << 12, DUP = 1ull << 13,
                  DRIGHT = 1ull << 14, DDOWN = 1ull << 15 };
}

struct Extent {
    uint64_t base = 0, size = 0;
    bool contains(uint64_t a, uint64_t n) const {
        return size != 0 && n <= size && a >= base && a - base <= size - n;
    }
};

struct ProcessInfo {
    bool attached = false;
    uint64_t pid = 0, title_id = 0;
    Extent main, heap, alias, aslr;
    uint8_t build_id[32] = {0};
};

enum class Proc { Attached, Absent, Error };                          // Error = service momentanément indisponible

// Accès à la console : implémenté par libnx (backend_switch.hpp) ou par un faux pour les tests.
class Backend {
public:
    virtual ~Backend() {}
    virtual Proc refresh(ProcessInfo &out) = 0;
    virtual bool read(uint64_t addr, void *buf, size_t n) = 0;
    virtual bool write(uint64_t addr, const void *buf, size_t n) = 0;
    virtual bool pad_set(uint64_t buttons, int32_t lx, int32_t ly, int32_t rx, int32_t ry) = 0;
    virtual void pad_detach() = 0;
    virtual uint64_t now_ms() = 0;
    virtual void log(const char *) {}
};

// ---------------------------------------------------------------------------------------
// Analyse de texte
// ---------------------------------------------------------------------------------------
inline std::vector<std::string> split(const std::string &s, char sep) {
    std::vector<std::string> out;
    size_t i = 0;
    while (true) {
        size_t j = s.find(sep, i);
        if (j == std::string::npos) { out.push_back(s.substr(i)); break; }
        out.push_back(s.substr(i, j - i));
        i = j + 1;
    }
    return out;
}

inline std::vector<std::string> words(const std::string &s) {
    std::vector<std::string> out;
    size_t i = 0;
    while (i < s.size()) {
        while (i < s.size() && (s[i] == ' ' || s[i] == '\t')) ++i;
        size_t j = i;
        while (j < s.size() && s[j] != ' ' && s[j] != '\t') ++j;
        if (j > i) out.push_back(s.substr(i, j - i));
        i = j;
    }
    return out;
}

inline bool is_hex_digit(char c) { return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'); }

inline bool parse_hex(const std::string &s, uint64_t &out) {          // 0x facultatif, 1 à 16 chiffres
    size_t i = (s.size() > 2 && s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) ? 2 : 0;
    if (i >= s.size() || s.size() - i > 16) return false;
    uint64_t v = 0;
    for (; i < s.size(); ++i) {
        if (!is_hex_digit(s[i])) return false;
        char c = s[i];
        v = (v << 4) | (uint64_t)(c <= '9' ? c - '0' : (c | 32) - 'a' + 10);
    }
    out = v;
    return true;
}

inline bool parse_uint(const std::string &s, uint64_t &out) {          // décimal, ou hexadécimal avec 0x
    if (s.size() > 2 && s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) return parse_hex(s, out);
    if (s.empty() || s.size() > 18) return false;
    uint64_t v = 0;
    for (char c : s) {
        if (c < '0' || c > '9') return false;
        v = v * 10 + (uint64_t)(c - '0');
    }
    out = v;
    return true;
}

inline bool parse_int(const std::string &s, int64_t &out) {
    bool neg = !s.empty() && (s[0] == '-' || s[0] == '+');
    uint64_t v;
    if (!parse_uint(neg ? s.substr(1) : s, v) || v > 0x7FFFFFFFull) return false;
    out = (neg && s[0] == '-') ? -(int64_t)v : (int64_t)v;
    return true;
}

inline bool parse_float(const std::string &s, float &out) {
    if (s.empty() || s.size() > 24) return false;
    char *end = nullptr;
    double d = strtod(s.c_str(), &end);
    if (end == s.c_str() || *end != '\0' || !std::isfinite(d) || std::fabs(d) > 1e12) return false;
    out = (float)d;
    return true;
}

inline bool hex_decode(const std::string &s, std::vector<uint8_t> &out) {
    size_t i = (s.size() > 2 && s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) ? 2 : 0;
    if ((s.size() - i) == 0 || (s.size() - i) % 2 != 0) return false;
    out.clear();
    for (; i < s.size(); i += 2) {
        if (!is_hex_digit(s[i]) || !is_hex_digit(s[i + 1])) return false;
        uint64_t b;
        if (!parse_hex(s.substr(i, 2), b)) return false;
        out.push_back((uint8_t)b);
    }
    return true;
}

inline std::string hex_encode(const uint8_t *p, size_t n) {
    static const char *d = "0123456789ABCDEF";
    std::string s;
    s.reserve(n * 2);
    for (size_t i = 0; i < n; ++i) { s += d[p[i] >> 4]; s += d[p[i] & 15]; }
    return s;
}

inline std::string hex64(uint64_t v) { char b[24]; snprintf(b, sizeof b, "%llX", (unsigned long long)v); return b; }

inline bool button_mask(const std::string &name, uint64_t &mask) {
    static const struct { const char *n; uint64_t m; } T[] = {
        {"A", btn::A}, {"B", btn::B}, {"X", btn::X}, {"Y", btn::Y}, {"LSTICK", btn::LSTICK}, {"RSTICK", btn::RSTICK},
        {"L", btn::L}, {"R", btn::R}, {"ZL", btn::ZL}, {"ZR", btn::ZR}, {"PLUS", btn::PLUS}, {"MINUS", btn::MINUS},
        {"DLEFT", btn::DLEFT}, {"DUP", btn::DUP}, {"DRIGHT", btn::DRIGHT}, {"DDOWN", btn::DDOWN}};
    for (auto &e : T) if (name == e.n) { mask = e.m; return true; }
    return false;                                                      // HOME et CAPTURE volontairement exclus
}

// ---------------------------------------------------------------------------------------
// Séquences de boutons (clickSeq) : A,W250,+X,W500,-X,%0,32767,W2000,%0,0
// ---------------------------------------------------------------------------------------
struct Step {
    enum Type : uint8_t { PRESS, RELEASE, LSTICK, RSTICK, WAIT } t = WAIT;
    uint64_t a = 0;
    int32_t x = 0, y = 0;
};

inline int32_t clamp_stick(int64_t v) { return (int32_t)std::max<int64_t>(-32767, std::min<int64_t>(32767, v)); }

inline bool parse_sequence(const std::string &seq, std::vector<Step> &out, std::string &err, uint64_t click_ms) {
    out.clear();
    uint64_t total = 0;
    std::vector<std::string> tok = split(seq, ',');
    for (size_t i = 0; i < tok.size(); ++i) {
        const std::string &t = tok[i];
        Step s;
        if (t.empty()) { err = "jeton vide"; return false; }
        if (t[0] == 'W') {
            uint64_t ms;
            if (!parse_uint(t.substr(1), ms) || ms > MAX_WAIT_MS) { err = "attente invalide"; return false; }
            s.t = Step::WAIT; s.a = ms; total += ms;
            out.push_back(s);
        } else if (t[0] == '%' || t[0] == '&') {
            int64_t x, y;
            if (i + 1 >= tok.size() || !parse_int(t.substr(1), x) || !parse_int(tok[i + 1], y)) { err = "stick invalide"; return false; }
            ++i;
            s.t = t[0] == '%' ? Step::LSTICK : Step::RSTICK; s.x = clamp_stick(x); s.y = clamp_stick(y);
            out.push_back(s);
        } else if (t[0] == '+' || t[0] == '-') {
            if (!button_mask(t.substr(1), s.a)) { err = "bouton inconnu"; return false; }
            s.t = t[0] == '+' ? Step::PRESS : Step::RELEASE;
            out.push_back(s);
        } else {
            if (!button_mask(t, s.a)) { err = "bouton inconnu"; return false; }
            Step p, w, r;
            p.t = Step::PRESS; p.a = s.a; w.t = Step::WAIT; w.a = click_ms; r.t = Step::RELEASE; r.a = s.a;
            out.push_back(p); out.push_back(w); out.push_back(r);
            total += click_ms;
        }
        if (out.size() > MAX_STEPS || total > MAX_SEQ_MS) { err = "séquence trop longue"; return false; }
    }
    if (out.empty()) { err = "séquence vide"; return false; }
    return true;
}

struct Channel {
    bool active = false;
    std::vector<Step> steps;
    size_t idx = 0;
    uint64_t due = 0;
};

struct JournalEntry {
    uint64_t off = 0;
    uint8_t orig[MAX_POKE];
    size_t len = 0;
    uint64_t deadline = 0;                                              // 0 = pas d'expiration
};

struct Filter {
    bool active = false;
    uint64_t id = 0;
    uint64_t chain[MAX_CHAIN];
    size_t n = 0;
    float vmin = -1e9f, vmax = 1e9f, spos = 1.0f, sneg = 1.0f;
    uint64_t period = 66, next = 0, deadline = 0;
    uint64_t addr = 0, addr_at = 0;
    int errors = 0, total_errors = 0;
};

inline float apply_filter(float v, const Filter &f) {
    v *= (v > 0 ? f.spos : f.sneg);
    return std::max(f.vmin, std::min(f.vmax, v));
}

// ---------------------------------------------------------------------------------------
// Noyau
// ---------------------------------------------------------------------------------------
class Core {
public:
    explicit Core(Backend &b, const char *token = "") : b_(b), token_(token ? token : "") {}

    // Une ligne de commande -> réponse (sans fin de ligne). has_reply=false : rien à envoyer.
    std::string handle(const std::string &line, bool &has_reply);
    void tick();
    void client_connected();
    void client_disconnected();
    bool ack_mode() const { return ack_; }

    // Accès pour les tests
    const ProcessInfo &info() const { return info_; }
    size_t journal_size() const { return journal_.size(); }
    uint64_t buttons() const { return buttons_; }
    int32_t stick(int i) const { return i == 0 ? lx_ : i == 1 ? ly_ : i == 2 ? rx_ : ry_; }
    size_t filters_active() const { size_t n = 0; for (auto &f : filters_) n += f.active; return n; }
    size_t channels_active() const { size_t n = 0; for (auto &c : channels_) n += c.active; return n; }

private:
    Backend &b_;
    ProcessInfo info_;
    std::string token_;
    bool ack_ = false, client_ = false, authed_ = false;
    uint64_t last_refresh_ = 0, idle_since_ = 0, click_ms_ = DEFAULT_CLICK_MS;
    bool refreshed_once_ = false;
    uint64_t buttons_ = 0, held_since_[16] = {0};
    int32_t lx_ = 0, ly_ = 0, rx_ = 0, ry_ = 0;
    Channel channels_[MAX_CHANNELS];
    std::vector<JournalEntry> journal_;
    Filter filters_[MAX_FILTERS];

    std::string ok(bool &has, const std::string &payload = "") { has = ack_; return payload.empty() ? "OK" : "OK " + payload; }
    std::string err(bool &has, const std::string &m) { has = true; return "ERR " + m; }
    std::string value(bool &has, const std::string &v) { has = true; return v; }

    void refresh_process(bool force);
    void reset_session(const char *why);
    bool plausible(uint64_t a) const;
    bool in_process(uint64_t a, uint64_t n) const;
    bool read_u64(uint64_t a, uint64_t &v) { return in_process(a, 8) && b_.read(a, &v, 8); }
    bool resolve_chain(const uint64_t *chain, size_t n, uint64_t &out, std::string &why);
    void pad_push();
    void pad_neutral();
    void stop_channels();
    bool start_channel(const std::vector<Step> &steps, uint64_t now);
    void tick_channels(uint64_t now);
    bool restore_entry(const JournalEntry &e);
    size_t restore_all(bool only_expired, uint64_t now);
    void tick_filters(uint64_t now);

    std::string cmd_poke_main(const std::vector<std::string> &w, bool &has);
    std::string cmd_filter_start(const std::vector<std::string> &w, bool &has);
    std::string status() const;
};

inline std::string Core::status() const {
    char buf[320];
    snprintf(buf, sizeof buf, "attached=%d pid=%llu title=%016llX build=%s pad=%d journal=%zu filters=%zu seq=%zu",
             info_.attached ? 1 : 0, (unsigned long long)info_.pid, (unsigned long long)info_.title_id,
             hex_encode(info_.build_id, 8).c_str(), (buttons_ || lx_ || ly_ || rx_ || ry_) ? 1 : 0, journal_.size(),
             filters_active(), channels_active());
    return buf;
}

inline bool Core::plausible(uint64_t a) const {
    if (info_.aslr.size) return info_.aslr.contains(a, 1);
    return a >= 0x10000 && a < (1ull << 39);
}

inline bool Core::in_process(uint64_t a, uint64_t n) const {
    if (!info_.attached) return false;
    if (info_.aslr.size) return info_.aslr.contains(a, n);
    return info_.main.contains(a, n) || info_.heap.contains(a, n) || info_.alias.contains(a, n);
}

inline void Core::refresh_process(bool force) {
    uint64_t now = b_.now_ms();
    if (!force && refreshed_once_ && now - last_refresh_ < REFRESH_MS) return;
    last_refresh_ = now;
    refreshed_once_ = true;
    ProcessInfo fresh;
    Proc r = b_.refresh(fresh);
    if (r == Proc::Error) return;                                       // on garde l'état connu plutôt que de tout effacer
    if (r == Proc::Absent || !fresh.attached) {
        if (info_.attached) reset_session("jeu fermé");
        info_ = ProcessInfo();
        return;
    }
    if (info_.attached && info_.pid != fresh.pid) reset_session("nouveau processus");
    info_ = fresh;
}

inline void Core::reset_session(const char *why) {
    journal_.clear();                                                   // la mémoire du jeu est déjà repartie à zéro
    for (auto &f : filters_) f.active = false;
    stop_channels();
    pad_neutral();
    b_.log(why);
}

inline void Core::pad_push() { b_.pad_set(buttons_, lx_, ly_, rx_, ry_); }

inline void Core::pad_neutral() {
    buttons_ = 0; lx_ = ly_ = rx_ = ry_ = 0;
    for (auto &h : held_since_) h = 0;
    b_.pad_set(0, 0, 0, 0, 0);
}

inline void Core::stop_channels() {
    for (auto &c : channels_) { c.active = false; c.steps.clear(); c.idx = 0; }
}

inline bool Core::start_channel(const std::vector<Step> &steps, uint64_t now) {
    for (auto &c : channels_) {
        if (!c.active) { c.active = true; c.steps = steps; c.idx = 0; c.due = now; return true; }
    }
    return false;
}

inline void Core::tick_channels(uint64_t now) {
    bool changed = false;
    for (auto &c : channels_) {
        while (c.active && now >= c.due) {
            const Step &s = c.steps[c.idx];
            switch (s.t) {
            case Step::PRESS:
                buttons_ |= s.a; changed = true;
                for (int i = 0; i < 16; ++i) if ((s.a >> i) & 1) held_since_[i] = now ? now : 1;
                break;
            case Step::RELEASE: buttons_ &= ~s.a; changed = true; break;
            case Step::LSTICK: lx_ = s.x; ly_ = s.y; changed = true; break;
            case Step::RSTICK: rx_ = s.x; ry_ = s.y; changed = true; break;
            case Step::WAIT: c.due += s.a; break;
            }
            if (++c.idx >= c.steps.size()) { c.active = false; c.steps.clear(); }
        }
    }
    for (int i = 0; i < 16; ++i) {                                      // sécurité : aucun bouton ne reste bloqué
        if (((buttons_ >> i) & 1) && held_since_[i] && now - held_since_[i] > MAX_HOLD_MS) { buttons_ &= ~(1ull << i); changed = true; }
    }
    if (changed) pad_push();
}

inline bool Core::restore_entry(const JournalEntry &e) { return b_.write(info_.main.base + e.off, e.orig, e.len); }

inline size_t Core::restore_all(bool only_expired, uint64_t now) {
    size_t n = 0;
    for (size_t i = journal_.size(); i-- > 0;) {                        // ordre inverse : le branchement avant la cave de code
        const JournalEntry &e = journal_[i];
        if (only_expired && !(e.deadline && now >= e.deadline)) continue;
        if (restore_entry(e)) { journal_.erase(journal_.begin() + (long)i); ++n; }
    }
    return n;
}

inline bool Core::resolve_chain(const uint64_t *chain, size_t n, uint64_t &out, std::string &why) {
    if (n < 2 || n > MAX_CHAIN) { why = "chaîne de 2 à 12 éléments"; return false; }
    uint64_t v;
    if (!read_u64(info_.main.base + chain[0], v)) { why = "lecture impossible à l'étape 0"; return false; }
    for (size_t i = 1; i + 1 < n; ++i) {
        if (!plausible(v)) { why = "pointeur invalide à l'étape " + std::to_string(i); return false; }
        if (!read_u64(v + chain[i], v)) { why = "lecture impossible à l'étape " + std::to_string(i); return false; }
    }
    if (!plausible(v)) { why = "pointeur final invalide"; return false; }
    out = v + chain[n - 1];
    return true;
}

inline void Core::tick_filters(uint64_t now) {
    for (auto &f : filters_) {
        if (!f.active) continue;
        if (now >= f.deadline) { f.active = false; continue; }
        if (now < f.next) continue;
        f.next = now + f.period;
        std::string why;
        float v = 0;
        bool ok = true;
        if (!f.addr || now - f.addr_at > CHAIN_CACHE_MS) {
            ok = resolve_chain(f.chain, f.n, f.addr, why);
            f.addr_at = now;
        }
        if (ok && in_process(f.addr, 4) && b_.read(f.addr, &v, 4)) {
            if (std::isfinite(v) && std::fabs(v) <= 200.0f) {
                float nv = apply_filter(v, f);
                if (std::fabs(nv - v) > 1e-3f) ok = b_.write(f.addr, &nv, 4);
            }
        } else {
            ok = false;
        }
        if (ok) { f.errors = 0; continue; }
        f.addr = 0;
        ++f.total_errors;
        if (++f.errors >= 5) { f.active = false; b_.log("filtre interrompu"); }
    }
}

inline void Core::tick() {
    uint64_t now = b_.now_ms();
    refresh_process(false);
    tick_channels(now);
    if (!journal_.empty()) restore_all(true, now);
    tick_filters(now);
    if (!client_ && idle_since_ && !journal_.empty() && now - idle_since_ >= FAILSAFE_MS) {
        size_t n = restore_all(false, now);                             // le PC a disparu : on remet le jeu en ordre
        b_.log("sécurité : patchs restaurés après perte du PC");
        (void)n;
    }
}

inline void Core::client_connected() { client_ = true; idle_since_ = 0; ack_ = false; authed_ = false; }

inline void Core::client_disconnected() {
    client_ = false;
    idle_since_ = b_.now_ms() ? b_.now_ms() : 1;
    stop_channels();
    pad_neutral();
    ack_ = false;
}

inline std::string Core::cmd_poke_main(const std::vector<std::string> &w, bool &has) {
    uint64_t off, ttl = 0;
    std::vector<uint8_t> data;
    if (w.size() < 3 || w.size() > 4 || !parse_hex(w[1], off) || !hex_decode(w[2], data)) return err(has, "syntaxe : pokeMain <offset> <hex> [ttl_ms]");
    if (w.size() == 4 && (!parse_uint(w[3], ttl) || ttl == 0 || ttl > MAX_TTL_MS)) return err(has, "ttl invalide");
    if (data.empty() || data.size() > MAX_POKE) return err(has, "taille invalide");
    refresh_process(true);
    if (!info_.attached) return err(has, "jeu non lancé");
    if (!info_.main.contains(info_.main.base + off, data.size())) return err(has, "hors du module principal");
    uint64_t now = b_.now_ms();
    uint64_t deadline = ttl ? now + ttl : 0;
    JournalEntry *same = nullptr;
    for (auto &e : journal_) {
        bool overlap = off < e.off + e.len && e.off < off + data.size();
        if (overlap && e.off == off && e.len == data.size()) same = &e;
        else if (overlap) return err(has, "chevauchement avec un patch actif");
    }
    if (!same) {
        if (journal_.size() >= MAX_JOURNAL) return err(has, "journal plein");
        JournalEntry e;
        e.off = off; e.len = data.size(); e.deadline = deadline;
        if (!b_.read(info_.main.base + off, e.orig, e.len)) return err(has, "lecture de l'original impossible");
        if (!b_.write(info_.main.base + off, data.data(), data.size())) return err(has, "écriture impossible");
        if (memcmp(e.orig, data.data(), e.len) != 0) journal_.push_back(e);
        return ok(has);
    }
    if (!b_.write(info_.main.base + off, data.data(), data.size())) return err(has, "écriture impossible");
    if (memcmp(same->orig, data.data(), same->len) == 0) {              // retour à l'état d'origine
        journal_.erase(journal_.begin() + (same - &journal_[0]));
    } else if (ttl) {
        same->deadline = deadline;
    }
    return ok(has);
}

inline std::string Core::cmd_filter_start(const std::vector<std::string> &w, bool &has) {
    // filterStart <id> <ttl_ms> <hz> <min> <max> <scale_pos> <scale_neg> <chaîne hex...>
    if (w.size() < 10) return err(has, "syntaxe : filterStart id ttl hz min max spos sneg chaine...");
    Filter f;
    uint64_t ttl, hz;
    if (!parse_uint(w[1], f.id) || !parse_uint(w[2], ttl) || ttl == 0 || ttl > MAX_TTL_MS || !parse_uint(w[3], hz) || hz < 1 || hz > 60 ||
        !parse_float(w[4], f.vmin) || !parse_float(w[5], f.vmax) || !parse_float(w[6], f.spos) || !parse_float(w[7], f.sneg) || f.vmin > f.vmax)
        return err(has, "paramètres invalides");
    f.n = w.size() - 8;
    if (f.n < 2 || f.n > MAX_CHAIN) return err(has, "chaîne de 2 à 12 éléments");
    for (size_t i = 0; i < f.n; ++i) if (!parse_hex(w[8 + i], f.chain[i])) return err(has, "chaîne invalide");
    refresh_process(true);
    if (!info_.attached) return err(has, "jeu non lancé");
    std::string why;
    uint64_t addr;
    float probe;
    if (!resolve_chain(f.chain, f.n, addr, why)) return err(has, why);
    if (!in_process(addr, 4) || !b_.read(addr, &probe, 4) || !std::isfinite(probe) || std::fabs(probe) > 200.0f) return err(has, "valeur incohérente (jeu en chargement ?)");
    uint64_t now = b_.now_ms();
    f.active = true; f.period = std::max<uint64_t>(1, 1000 / hz); f.next = now; f.deadline = now + ttl; f.addr = addr; f.addr_at = now;
    Filter *slot = nullptr;
    for (auto &x : filters_) if (x.active && x.id == f.id) slot = &x;
    for (auto &x : filters_) if (!slot && !x.active) slot = &x;
    if (!slot) return err(has, "trop de filtres actifs");
    *slot = f;
    return ok(has);
}

inline std::string Core::handle(const std::string &raw, bool &has) {
    has = false;
    std::string line = raw;
    while (!line.empty() && (line.back() == '\r' || line.back() == '\n' || line.back() == ' ')) line.pop_back();
    std::vector<std::string> w = words(line);
    if (w.empty()) return "";
    const std::string &c = w[0];

    if (!token_.empty() && !authed_) {                                  // le port est ouvert sur le réseau local : jeton obligatoire
        if (c == "hello" && w.size() == 2 && w[1] == token_) { authed_ = true; ack_ = true; has = true; return std::string("totk-cc ") + VERSION + " proto=2"; }
        return err(has, "authentification requise : hello <jeton>");
    }
    if (c == "hello") { ack_ = true; has = true; return std::string("totk-cc ") + VERSION + " proto=2"; }
    if (c == "getVersion") return value(has, std::string("totk-cc ") + VERSION);
    if (c == "configure") {
        uint64_t v;
        if (w.size() == 3 && w[1] == "buttonClickSleepTime" && parse_uint(w[2], v)) click_ms_ = std::max<uint64_t>(20, std::min<uint64_t>(500, v));
        return ok(has);                                                 // les autres réglages de sys-botbase sont sans objet
    }

    refresh_process(false);
    if (c == "getStatus") return value(has, status());
    if (c == "getTitleID") { char b[20]; snprintf(b, sizeof b, "%016llX", (unsigned long long)(info_.attached ? info_.title_id : 0)); return value(has, b); }
    if (c == "getBuildID") return value(has, hex_encode(info_.build_id, 8));
    if (c == "getMainNsoBase") return info_.attached ? value(has, hex64(info_.main.base)) : err(has, "jeu non lancé");

    if (c == "peekMain" || c == "peekAbsolute") {
        uint64_t a, n;
        if (w.size() != 3 || !parse_hex(w[1], a) || !parse_uint(w[2], n) || n == 0 || n > MAX_PEEK) return err(has, "syntaxe : " + c + " <adresse> <taille>");
        if (!info_.attached) return err(has, "jeu non lancé");
        if (c == "peekMain") a += info_.main.base;
        std::vector<uint8_t> buf(n);
        if (!in_process(a, n) || !b_.read(a, buf.data(), n)) return err(has, "lecture impossible");
        return value(has, hex_encode(buf.data(), n));
    }
    if (c == "pokeMain") return cmd_poke_main(w, has);
    if (c == "pokeAbsolute") {
        uint64_t a;
        std::vector<uint8_t> d;
        if (w.size() != 3 || !parse_hex(w[1], a) || !hex_decode(w[2], d) || d.empty() || d.size() > MAX_POKE) return err(has, "syntaxe : pokeAbsolute <adresse> <hex>");
        if (!info_.attached) return err(has, "jeu non lancé");
        if (info_.main.contains(a, d.size())) return err(has, "le code passe par pokeMain");  // les patchs doivent rester annulables
        if (!in_process(a, d.size()) || !b_.write(a, d.data(), d.size())) return err(has, "écriture impossible");
        return ok(has);
    }
    if (c == "pointerAll") {
        uint64_t chain[MAX_CHAIN];
        if (w.size() < 3 || w.size() - 1 > MAX_CHAIN) return err(has, "syntaxe : pointerAll <décalages hex...>");
        for (size_t i = 1; i < w.size(); ++i) if (!parse_hex(w[i], chain[i - 1])) return err(has, "décalage invalide");
        if (!info_.attached) return err(has, "jeu non lancé");
        uint64_t out;
        std::string why;
        if (!resolve_chain(chain, w.size() - 1, out, why)) return err(has, why);
        return value(has, hex64(out));
    }

    if (c == "click" || c == "press" || c == "release") {
        uint64_t m;
        if (w.size() != 2 || !button_mask(w[1], m)) return err(has, "bouton inconnu");
        if (c == "click") {
            std::vector<Step> s;
            std::string e;
            parse_sequence(w[1], s, e, click_ms_);
            if (!start_channel(s, b_.now_ms())) return err(has, "trop de séquences en cours");
        } else if (c == "press") {
            buttons_ |= m;
            for (int i = 0; i < 16; ++i) if ((m >> i) & 1) held_since_[i] = b_.now_ms() ? b_.now_ms() : 1;
            pad_push();
        } else {
            buttons_ &= ~m;
            pad_push();
        }
        return ok(has);
    }
    if (c == "setStick") {
        int64_t x, y;
        if (w.size() != 4 || (w[1] != "LEFT" && w[1] != "RIGHT") || !parse_int(w[2], x) || !parse_int(w[3], y)) return err(has, "syntaxe : setStick LEFT|RIGHT x y");
        if (w[1] == "LEFT") { lx_ = clamp_stick(x); ly_ = clamp_stick(y); } else { rx_ = clamp_stick(x); ry_ = clamp_stick(y); }
        pad_push();
        return ok(has);
    }
    if (c == "clickSeq") {
        std::vector<Step> s;
        std::string e;
        if (w.size() != 2 || !parse_sequence(w[1], s, e, click_ms_)) return err(has, "séquence invalide : " + (w.size() == 2 ? e : std::string("syntaxe")));
        if (!start_channel(s, b_.now_ms())) return err(has, "trop de séquences en cours");
        return ok(has);
    }
    if (c == "clickCancel" || c == "detachController") {
        stop_channels();
        pad_neutral();
        if (c == "detachController") b_.pad_detach();
        return ok(has);
    }

    if (c == "restoreAll") {
        if (!info_.attached) { journal_.clear(); return ok(has, "0"); }
        size_t n = restore_all(false, b_.now_ms());
        return ok(has, std::to_string(n));
    }
    if (c == "journal") return value(has, std::to_string(journal_.size()));
    if (c == "filterStart") return cmd_filter_start(w, has);
    if (c == "filterStop") {
        uint64_t id;
        if (w.size() != 2 || !parse_uint(w[1], id)) return err(has, "syntaxe : filterStop <id>");
        for (auto &f : filters_) if (f.active && f.id == id) f.active = false;
        return ok(has);
    }
    if (c == "filterStopAll") { for (auto &f : filters_) f.active = false; return ok(has); }
    if (c == "filterStatus") {
        std::string s;
        uint64_t now = b_.now_ms();
        for (auto &f : filters_) {
            if (!f.active) continue;
            char b[64];
            snprintf(b, sizeof b, "%s%llu:%llu:%d", s.empty() ? "" : ",", (unsigned long long)f.id, (unsigned long long)(f.deadline > now ? f.deadline - now : 0), f.total_errors);
            s += b;
        }
        return value(has, s.empty() ? "-" : s);
    }
    return err(has, "commande inconnue : " + c);
}

}  // namespace cc
