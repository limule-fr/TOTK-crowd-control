// TOTK Crowd Control — sysmodule Atmosphère. Écoute sur le port TCP 6500 et pilote le jeu pour le pont PC.
// Aucune dépendance aux services d'applet : c'est un vrai sysmodule (AppletType_None).
#include <switch.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <unistd.h>
#include <string>
#include "protocol.hpp"
#include "backend_switch.hpp"
#include "logger/logger.hpp"

static bool g_fs_initialized = false;
static bool g_sdmc_mounted = false;
static bool g_logger_initialized = false;

#define CROWD_CONTROL_PORT 6500
#ifndef CC_TOKEN
#define CC_TOKEN ""   // défini par « make CC_TOKEN=... » : jeton partagé avec config.json du PC
#endif
#define INNER_HEAP_SIZE 0x100000

extern "C" {
u32 __nx_applet_type = AppletType_None;
size_t nx_inner_heap_size = INNER_HEAP_SIZE;
char nx_inner_heap[INNER_HEAP_SIZE];
void __libnx_initheap(void);
void __appInit(void);
void __appExit(void);
}

void __libnx_initheap(void) {
    extern char *fake_heap_start;
    extern char *fake_heap_end;
    fake_heap_start = nx_inner_heap;
    fake_heap_end = nx_inner_heap + nx_inner_heap_size;
}

void __appInit(void) {
    Result rc = smInitialize();

    if (R_FAILED(rc)) {
        diagAbortWithResult(
            MAKERESULT(Module_Libnx, LibnxError_InitFail_SM)
        );
    }

    rc = setsysInitialize();

    if (R_SUCCEEDED(rc)) {
        SetSysFirmwareVersion fw;

        if (R_SUCCEEDED(setsysGetFirmwareVersion(&fw))) {
            hosversionSet(
                MAKEHOSVERSION(fw.major, fw.minor, fw.micro)
            );
        }

        setsysExit();
    }

    rc = fsInitialize();

    if (R_SUCCEEDED(rc)) {
        g_fs_initialized = true;

        rc = fsdevMountSdmc();

        if (R_SUCCEEDED(rc)) {
            g_sdmc_mounted = true;
        }
    }
}

void __appExit(void) {
    if (g_logger_initialized) {
        cc::log::breadcrumb("app:exit");
        cc::log::shutdown();
        g_logger_initialized = false;
    }

    if (g_sdmc_mounted) {
        fsdevUnmountDevice("sdmc");
        g_sdmc_mounted = false;
    }

    if (g_fs_initialized) {
        fsExit();
        g_fs_initialized = false;
    }

    smExit();
}

static int g_listen = -1, g_client = -1;
static bool g_net_ok = false;

static bool net_up() {
    if (g_net_ok) return true;

    SocketInitConfig cfg = *socketGetDefaultInitConfig();
    cfg.tcp_tx_buf_size = 0x1000;
    cfg.tcp_rx_buf_size = 0x1000;
    cfg.tcp_tx_buf_max_size = 0x4000;
    cfg.tcp_rx_buf_max_size = 0x4000;
    cfg.udp_tx_buf_size = 0x2400;
    cfg.udp_rx_buf_size = 0xA500;
    cfg.sb_efficiency = 1;

    Result rc = socketInitialize(&cfg);
    g_net_ok = R_SUCCEEDED(rc);

    if (g_net_ok) {
        g_net_error_logged = false;
        CC_LOG_INFO("NET", "Network initialized.");
    } else if (!g_net_error_logged) {
        CC_LOG_ERROR("NET", "socketInitialize failed: 0x%08X",
                     (unsigned int)rc);
        g_net_error_logged = true;
    }

    return g_net_ok;
}

static void set_nonblocking(int fd) { fcntl(fd, F_SETFL, fcntl(fd, F_GETFL, 0) | O_NONBLOCK); }

static bool open_listener() {
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return false;
    int one = 1;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    struct sockaddr_in a;
    memset(&a, 0, sizeof a);
    a.sin_family = AF_INET;
    a.sin_addr.s_addr = INADDR_ANY;
    a.sin_port = htons(CROWD_CONTROL_PORT);
    if (bind(fd, (struct sockaddr *)&a, sizeof a) < 0 || listen(fd, 2) < 0) { close(fd); return false; }
    set_nonblocking(fd);
    g_listen = fd;
    return true;
}

static inline bool would_block() { return errno == EAGAIN || errno == EWOULDBLOCK; }

int main(int, char **) {
    SwitchBackend backend;
    cc::Core core(backend, CC_TOKEN);
    std::string in, out;
    uint64_t last_rx = 0;

    if (g_sdmc_mounted && cc::log::initialize()) {
    g_logger_initialized = true;

    cc::log::breadcrumb("main:start");
    CC_LOG_INFO("BOOT", "TOTK Crowd Control sysmodule started.");
}

    auto drop_client = [&]() {
        if (g_client >= 0) { close(g_client); g_client = -1; }
        in.clear(); out.clear();
        core.client_disconnected();                                     // manette neutre, séquences annulées, compte à rebours de sécurité
    };

    for (;;) {
        if (!net_up()) { svcSleepThread(1000000000ull); continue; }     // le réseau peut ne pas être prêt au démarrage
        if (g_listen < 0 && !open_listener()) { svcSleepThread(1000000000ull); continue; }

        int nfd = accept(g_listen, nullptr, nullptr);
        if (nfd >= 0) {
            if (g_client >= 0) drop_client();                           // un nouveau PC remplace l'ancien (connexion morte éventuelle)
            g_client = nfd;
            set_nonblocking(g_client);
            core.client_connected();
            last_rx = backend.now_ms();
        } else if (!would_block()) {                                    // écouteur cassé (veille, réseau coupé) : on le recrée
            close(g_listen);
            g_listen = -1;
        }

        if (g_client >= 0) {
            char tmp[512];
            ssize_t n = recv(g_client, tmp, sizeof tmp, 0);
            if (n > 0) {
                in.append(tmp, (size_t)n);
                last_rx = backend.now_ms();
                size_t pos;
                while (g_client >= 0 && (pos = in.find('\n')) != std::string::npos) {
                    std::string line = in.substr(0, pos);
                    in.erase(0, pos + 1);
                    bool has = false;
                    std::string reply = core.handle(line, has);
                    if (has) out += reply + "\n";
                }
                if (in.size() > 4096) in.clear();                       // ligne démesurée : on la jette
            } else if (n == 0 || !would_block()) {
                drop_client();
            }
            if (g_client >= 0 && !out.empty()) {
                ssize_t sent = send(g_client, out.data(), out.size(), 0);
                if (sent > 0) out.erase(0, (size_t)sent);
                else if (sent < 0 && !would_block()) drop_client();
                if (out.size() > 65536) drop_client();
            }
            if (g_client >= 0 && backend.now_ms() - last_rx > cc::CLIENT_IDLE_MS) drop_client();   // PC muet : liaison perdue
        }

        core.tick();
        svcSleepThread(4000000ull);                                     // 4 ms
    }
    return 0;
}
