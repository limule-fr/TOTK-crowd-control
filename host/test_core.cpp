// Tests du noyau sur PC : g++ -std=c++17 -fsanitize=address,undefined host/test_core.cpp -o test_core && ./test_core
#include <cstdio>
#include <random>
#include "mock_backend.hpp"

using namespace cc;
static int g_fail = 0, g_checks = 0;
#define CHECK(c) do { ++g_checks; if (!(c)) { ++g_fail; printf("ECHEC %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)

static std::string run(Core &c, const std::string &l) { bool h; std::string r = c.handle(l, h); return h ? r : "<aucune>"; }

struct Rig {
    MockBackend b; Core c;
    Rig() : c(b) { c.client_connected(); run(c, "hello"); }
};
static const std::vector<uint64_t> CHAIN = {0x3AD99B8, 0x70, 0x40, 0xD0, 0xC0, 0x198, 0x38, 0xF4};
static const char *CHAIN_ARGS = "0x3AD99B8 0x70 0x40 0xD0 0xC0 0x198 0x38 0xF4";

static void t_basics() {
    Rig r;
    CHECK(run(r.c, "hello") == "totk-cc 0.2.2 proto=2");
    CHECK(run(r.c, "getTitleID") == "0100F2C0115B6000");
    CHECK(run(r.c, "getBuildID") == "277178B7DBA1B6D4");
    CHECK(run(r.c, "getMainNsoBase") == "8004000000");
    CHECK(run(r.c, "bidule") == "ERR commande inconnue : bidule");
    CHECK(run(r.c, "") == "<aucune>");
    CHECK(run(r.c, "configure mainLoopSleepTime 10") == "OK");
    CHECK(run(r.c, "getStatus").find("attached=1") == 0);
    // mode sys-botbase : pas d'accusé de réception
    Rig q; q.c.client_disconnected(); q.c.client_connected();
    CHECK(run(q.c, "configure mainLoopSleepTime 10") == "<aucune>");
    CHECK(run(q.c, "getTitleID") == "0100F2C0115B6000");
}

static void t_token() {
    MockBackend b; Core c(b, "s3cret");
    c.client_connected();
    CHECK(run(c, "getTitleID").rfind("ERR authentification", 0) == 0);
    CHECK(run(c, "pokeMain 0 0x00000000").rfind("ERR authentification", 0) == 0);
    CHECK(run(c, "hello").rfind("ERR authentification", 0) == 0);
    CHECK(run(c, "hello nope").rfind("ERR authentification", 0) == 0);
    CHECK(run(c, "hello s3cret") == "totk-cc 0.2.2 proto=2");
    CHECK(run(c, "getTitleID") == "0100F2C0115B6000");
    c.client_disconnected(); c.client_connected();                      // nouvelle session : il faut se ré-authentifier
    CHECK(run(c, "getTitleID").rfind("ERR authentification", 0) == 0);
}

static void t_no_game() {
    Rig r; r.b.attached = false; r.b.clock += 5000; r.c.tick();
    CHECK(run(r.c, "getTitleID") == "0000000000000000");
    CHECK(run(r.c, "getBuildID") == "0000000000000000");
    CHECK(run(r.c, "peekMain 0 4").rfind("ERR", 0) == 0);
    CHECK(run(r.c, "pokeMain 0 0x00000000").rfind("ERR", 0) == 0);
    CHECK(run(r.c, "pointerAll 0x10 0x20").rfind("ERR", 0) == 0);
}

static void t_peek_poke() {
    Rig r; r.b.set32(MOCK_MAIN + 0x31D398, 0x1F080800);
    CHECK(run(r.c, "peekMain 0x31D398 4") == "0008081F");
    CHECK(run(r.c, "pokeMain 0x31D398 0x4040201E") == "OK");
    CHECK(r.b.get32(MOCK_MAIN + 0x31D398) == 0x1E204040);
    CHECK(r.c.journal_size() == 1);
    CHECK(run(r.c, "pokeMain 0x31D398 0x0008081F") == "OK");             // restauration : l'entrée disparaît
    CHECK(r.c.journal_size() == 0);
    CHECK(run(r.c, "pokeMain 0x31D398 ZZ").rfind("ERR", 0) == 0);
    CHECK(run(r.c, "pokeMain 0x31D398 0x00112233445566778899").rfind("OK", 0) == 0);   // 10 octets autorisés
    CHECK(run(r.c, "pokeMain 0x31D39C 0x00000000").rfind("ERR chevauchement", 0) == 0);
    CHECK(run(r.c, "peekMain 0x31D398 0").rfind("ERR", 0) == 0);
    CHECK(run(r.c, "peekMain 0x31D398 99999").rfind("ERR", 0) == 0);
    CHECK(run(r.c, "peekMain 0x9999999999 4").rfind("ERR", 0) == 0);
    CHECK(run(r.c, "pokeMain 0x9999999999 0x00000000").rfind("ERR", 0) == 0);
    CHECK(run(r.c, "pokeAbsolute 0x8004000100 0x00000000") == "ERR le code passe par pokeMain");
}

static void t_ttl_and_failsafe() {
    Rig r; r.b.set32(MOCK_MAIN + 0x1000, 0x11111111); r.b.set32(MOCK_MAIN + 0x2000, 0x22222222);
    CHECK(run(r.c, "pokeMain 0x1000 0xAAAAAAAA 5000") == "OK");
    CHECK(run(r.c, "pokeMain 0x2000 0xBBBBBBBB 5000") == "OK");
    r.b.clock += 4999; r.c.tick();
    CHECK(r.b.get32(MOCK_MAIN + 0x1000) == 0xAAAAAAAA);
    r.b.clock += 2; r.c.tick();                                          // TTL écoulé : retour à l'original
    CHECK(r.b.get32(MOCK_MAIN + 0x1000) == 0x11111111);
    CHECK(r.b.get32(MOCK_MAIN + 0x2000) == 0x22222222);
    CHECK(r.c.journal_size() == 0);
    // pas de TTL : survit... jusqu'à la perte du PC
    CHECK(run(r.c, "pokeMain 0x1000 0xAAAAAAAA") == "OK");
    r.b.clock += 60000; r.c.tick();
    CHECK(r.b.get32(MOCK_MAIN + 0x1000) == 0xAAAAAAAA);                  // PC toujours connecté
    r.c.client_disconnected();
    r.b.clock += 29000; r.c.tick();
    CHECK(r.b.get32(MOCK_MAIN + 0x1000) == 0xAAAAAAAA);
    r.b.clock += 2000; r.c.tick();
    CHECK(r.b.get32(MOCK_MAIN + 0x1000) == 0x11111111);                  // sécurité : patch annulé
    // restoreAll explicite, dans l'ordre inverse
    r.c.client_connected(); run(r.c, "hello");
    run(r.c, "pokeMain 0x1000 0xAAAAAAAA"); run(r.c, "pokeMain 0x2000 0xBBBBBBBB");
    CHECK(run(r.c, "restoreAll") == "OK 2");
    CHECK(r.b.get32(MOCK_MAIN + 0x2000) == 0x22222222);
}

static void t_sequences() {
    Rig r;
    CHECK(run(r.c, "clickSeq A,W250,+X,W500,-X,%0,32767,W200,%0,0") == "OK");
    r.c.tick();
    CHECK(r.c.buttons() == btn::A);                                      // appui immédiat
    r.b.clock += 69; r.c.tick(); CHECK(r.c.buttons() == btn::A);
    r.b.clock += 2; r.c.tick(); CHECK(r.c.buttons() == 0);               // relâché à 70 ms
    r.b.clock += 250; r.c.tick(); CHECK(r.c.buttons() == btn::X);       // après W250
    r.b.clock += 500; r.c.tick(); CHECK(r.c.buttons() == 0 && r.c.stick(1) == 32767);
    r.b.clock += 200; r.c.tick(); CHECK(r.c.stick(1) == 0 && r.c.channels_active() == 0);
    // refus propres
    CHECK(run(r.c, "clickSeq A,HOME").rfind("ERR", 0) == 0);
    CHECK(run(r.c, "clickSeq W99999").rfind("ERR", 0) == 0);
    CHECK(run(r.c, "clickSeq %5").rfind("ERR", 0) == 0);
    CHECK(run(r.c, "clickSeq").rfind("ERR", 0) == 0);
    CHECK(run(r.c, "click HOME").rfind("ERR", 0) == 0);
    std::string big = "A"; for (int i = 0; i < 300; ++i) big += ",W1";
    CHECK(run(r.c, "clickSeq " + big).rfind("ERR", 0) == 0);
    // stick extrêmes
    CHECK(run(r.c, "setStick LEFT 0 -32768") == "OK");
    CHECK(r.c.stick(1) == -32767);
    CHECK(run(r.c, "setStick MIDDLE 0 0").rfind("ERR", 0) == 0);
    // clickCancel remet tout à zéro
    run(r.c, "press ZL"); run(r.c, "clickSeq +B,W5000,-B");
    r.b.clock += 10; r.c.tick();
    CHECK(r.c.buttons() == (btn::ZL | btn::B));
    CHECK(run(r.c, "clickCancel") == "OK");
    CHECK(r.c.buttons() == 0 && r.c.channels_active() == 0);
    // 4 canaux maximum
    for (int i = 0; i < 4; ++i) CHECK(run(r.c, "clickSeq W1000") == "OK");
    CHECK(run(r.c, "clickSeq W1000") == "ERR trop de séquences en cours");
}

static void t_hold_watchdog_and_disconnect() {
    Rig r;
    run(r.c, "press ZL");
    CHECK(r.c.buttons() == btn::ZL);
    r.b.clock += 19000; r.c.tick(); CHECK(r.c.buttons() == btn::ZL);
    r.b.clock += 1500; r.c.tick(); CHECK(r.c.buttons() == 0);            // relâché de force après 20 s
    run(r.c, "press A"); run(r.c, "setStick RIGHT 1000 1000");
    r.c.client_disconnected();
    CHECK(r.c.buttons() == 0 && r.c.stick(2) == 0);                      // déconnexion : manette neutre
}

static void t_pointer() {
    Rig r; r.b.build_chain(CHAIN, MOCK_HEAP + 0x500000);
    CHECK(run(r.c, std::string("pointerAll ") + CHAIN_ARGS) == hex64(MOCK_HEAP + 0x500000));
    r.b.set64(MOCK_MAIN + 0x3AD99B8, 0);                                 // pointeur nul (chargement)
    CHECK(run(r.c, std::string("pointerAll ") + CHAIN_ARGS).rfind("ERR", 0) == 0);
    r.b.set64(MOCK_MAIN + 0x3AD99B8, 0xDEADBEEF);                        // hors de l'espace du processus
    CHECK(run(r.c, std::string("pointerAll ") + CHAIN_ARGS).rfind("ERR", 0) == 0);
    CHECK(run(r.c, "pointerAll 0x10").rfind("ERR", 0) == 0);
    CHECK(run(r.c, "pointerAll 0xZZ 0x10").rfind("ERR", 0) == 0);
}

static void t_filter() {
    Rig r; uint64_t vy = MOCK_HEAP + 0x500000; r.b.build_chain(CHAIN, vy);
    r.b.setf(vy, -12.0f);
    std::string start = std::string("filterStart 7 3000 15 -2.5 1000000000 1 1 ") + CHAIN_ARGS;
    CHECK(run(r.c, start) == "OK");
    CHECK(r.c.filters_active() == 1);
    r.b.clock += 70; r.c.tick();
    CHECK(std::fabs(r.b.getf(vy) - (-2.5f)) < 1e-4f);
    r.b.setf(vy, 4.0f); r.b.clock += 70; r.c.tick();
    CHECK(std::fabs(r.b.getf(vy) - 4.0f) < 1e-4f);                       // montée inchangée
    CHECK(run(r.c, "filterStatus").rfind("7:", 0) == 0);
    r.b.setf(vy, -12.0f); r.b.clock += 3000; r.c.tick();                 // TTL écoulé
    r.b.clock += 70; r.c.tick();
    CHECK(r.c.filters_active() == 0 && std::fabs(r.b.getf(vy) + 12.0f) < 1e-4f);
    CHECK(run(r.c, "filterStatus") == "-");
    // valeur incohérente : refus
    r.b.setf(vy, 1e20f);
    CHECK(run(r.c, start).rfind("ERR valeur incoh", 0) == 0);
    // redémarrage du même id remplace, arrêt explicite
    r.b.setf(vy, -12.0f);
    CHECK(run(r.c, start) == "OK"); CHECK(run(r.c, start) == "OK"); CHECK(r.c.filters_active() == 1);
    CHECK(run(r.c, "filterStop 7") == "OK"); CHECK(r.c.filters_active() == 0);
    // échelles (gravité écrasante)
    CHECK(run(r.c, std::string("filterStart 8 5000 15 -35 1000000000 0.6 1.1 ") + CHAIN_ARGS) == "OK");
    r.b.setf(vy, -10.0f); r.b.clock += 70; r.c.tick(); CHECK(std::fabs(r.b.getf(vy) + 11.0f) < 1e-3f);
    r.b.setf(vy, 5.0f); r.b.clock += 70; r.c.tick(); CHECK(std::fabs(r.b.getf(vy) - 3.0f) < 1e-3f);
    CHECK(run(r.c, "filterStopAll") == "OK" && r.c.filters_active() == 0);
    CHECK(run(r.c, "filterStart 1 0 15 -1 1 1 1 0x10 0x20").rfind("ERR", 0) == 0);          // ttl nul
    CHECK(run(r.c, "filterStart 1 1000 15 5 -5 1 1 0x10 0x20").rfind("ERR", 0) == 0);       // min > max
    // chaîne qui casse en cours de route : le filtre s'arrête après 5 erreurs, sans planter
    CHECK(run(r.c, std::string("filterStart 9 60000 15 -2.5 1000000000 1 1 ") + CHAIN_ARGS) == "OK");
    r.b.set64(MOCK_MAIN + 0x3AD99B8, 0);
    for (int i = 0; i < 60; ++i) { r.b.clock += 70; r.c.tick(); }   // le cache de 2 s expire, puis 5 échecs
    CHECK(r.c.filters_active() == 0);
}

static void t_process_changes() {
    Rig r; r.b.set32(MOCK_MAIN + 0x1000, 0x11111111);
    run(r.c, "pokeMain 0x1000 0xAAAAAAAA");
    CHECK(r.c.journal_size() == 1);
    r.b.service_error = true; r.b.clock += 2000; r.c.tick();            // panne passagère du service : rien n'est effacé
    CHECK(r.c.journal_size() == 1);
    r.b.service_error = false; r.b.pid = 200; r.b.clock += 2000; r.c.tick();   // jeu relancé : mémoire neuve
    CHECK(r.c.journal_size() == 0);
    r.b.attached = false; r.b.clock += 2000; r.c.tick();
    CHECK(!r.c.info().attached);
}

static void t_fuzz() {
    Rig r; r.b.build_chain(CHAIN, MOCK_HEAP + 0x500000);
    std::mt19937 rng(12345);
    const char *frag[] = {"peekMain", "pokeMain", "pokeAbsolute", "peekAbsolute", "pointerAll", "clickSeq", "click", "press", "release",
                          "setStick", "filterStart", "filterStop", "restoreAll", "configure", "hello", "A", "ZL", "LEFT", "%", "&", ",", "W",
                          "0x", "FFFFFFFFFFFFFFFF", "-1", "99999999999999999999", "nan", "inf", "1e999", "0x8004000000", "\r", "\t", "+", "-"};
    for (int i = 0; i < 40000; ++i) {
        std::string l;
        int n = 1 + (int)(rng() % 6);
        for (int j = 0; j < n; ++j) { l += frag[rng() % (sizeof frag / sizeof *frag)]; if (rng() % 3) l += (rng() % 2 ? " " : ""); }
        if (rng() % 7 == 0) for (int j = 0; j < 8; ++j) l += (char)(rng() % 256);
        bool h; r.c.handle(l, h);
        r.b.clock += rng() % 40; r.c.tick();
        if (i % 500 == 0) { r.c.client_disconnected(); r.c.client_connected(); }
    }
    CHECK(true);                                                        // survécu, sans erreur ASan/UBSan
}

int main() {
    t_basics(); t_token(); t_no_game(); t_peek_poke(); t_ttl_and_failsafe(); t_sequences(); t_hold_watchdog_and_disconnect();
    t_pointer(); t_filter(); t_process_changes(); t_fuzz();
    printf("%d vérifications, %d échec(s)\n", g_checks, g_fail);
    return g_fail ? 1 : 0;
}
