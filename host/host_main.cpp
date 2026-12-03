// Serveur TCP de test : le même noyau que sur la Switch, avec une mémoire simulée.
// Usage : host_main <port> [chaîne hex séparée par des virgules] ; commandes de contrôle préfixées par '!'.
#include <arpa/inet.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <unistd.h>
#include <csignal>
#include "mock_backend.hpp"

using namespace cc;

static std::string control(MockBackend &b, Core &core, const std::string &line, bool &quit) {
    std::vector<std::string> w = words(line.substr(1));
    if (w.empty()) return "ERR";
    uint64_t a, v;
    if (w[0] == "quit") { quit = true; return "OK"; }
    if (w[0] == "setmem" && w.size() == 3 && parse_hex(w[1], a)) {                // !setmem <décalage main> <hex>
        std::vector<uint8_t> d; if (!hex_decode(w[2], d)) return "ERR";
        b.write(MOCK_MAIN + a, d.data(), d.size()); return "OK";
    }
    if (w[0] == "getmem" && w.size() == 3 && parse_hex(w[1], a) && parse_uint(w[2], v)) {
        std::vector<uint8_t> d(v); b.read(MOCK_MAIN + a, d.data(), v); return hex_encode(d.data(), v);
    }
    if (w[0] == "setf32" && w.size() == 3 && parse_hex(w[1], a)) { float f; if (!parse_float(w[2], f)) return "ERR"; b.setf(a, f); return "OK"; }
    if (w[0] == "getf32" && w.size() == 2 && parse_hex(w[1], a)) { char s[32]; snprintf(s, sizeof s, "%.4f", b.getf(a)); return s; }
    if (w[0] == "chain" && w.size() == 3 && parse_hex(w[2], a)) {                 // !chain 0x..,0x.. <adresse cible>
        std::vector<uint64_t> c; for (auto &t : split(w[1], ',')) { uint64_t x; if (!parse_hex(t, x)) return "ERR"; c.push_back(x); }
        b.build_chain(c, a); return "OK";
    }
    if (w[0] == "padlog") { std::string s; for (auto &l : b.padlog) s += l + ";"; return s.empty() ? "-" : s; }
    if (w[0] == "attach" && w.size() == 2) { b.attached = w[1] == "1"; return "OK"; }
    if (w[0] == "pid" && w.size() == 2 && parse_uint(w[1], v)) { b.pid = v; return "OK"; }
    return "ERR";
}

int main(int argc, char **argv) {
    signal(SIGPIPE, SIG_IGN);
    int port = argc > 1 ? atoi(argv[1]) : 6500;
    MockBackend b; b.real_clock = true;
    Core core(b, argc > 2 ? argv[2] : "");
    int srv = socket(AF_INET, SOCK_STREAM, 0), one = 1;
    setsockopt(srv, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    sockaddr_in addr = {}; addr.sin_family = AF_INET; addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK); addr.sin_port = htons((uint16_t)port);
    if (bind(srv, (sockaddr *)&addr, sizeof addr) < 0 || listen(srv, 2) < 0) { perror("bind"); return 1; }
    fcntl(srv, F_SETFL, O_NONBLOCK);
    printf("READY %d\n", port); fflush(stdout);
    int cl = -1; std::string buf; bool quit = false;
    uint64_t last_rx = 0;
    while (!quit) {
        int nfd = accept(srv, nullptr, nullptr);
        if (nfd >= 0) {
            if (cl >= 0) { close(cl); core.client_disconnected(); }
            cl = nfd; fcntl(cl, F_SETFL, O_NONBLOCK); buf.clear(); core.client_connected(); last_rx = b.now_ms();
        }
        if (cl >= 0) {
            char tmp[512];
            ssize_t n = recv(cl, tmp, sizeof tmp, 0);
            if (n > 0) { buf.append(tmp, (size_t)n); last_rx = b.now_ms(); }
            else if ((n == 0) || (n < 0 && errno != EAGAIN && errno != EWOULDBLOCK)) { close(cl); cl = -1; core.client_disconnected(); }
            size_t pos;
            while (cl >= 0 && (pos = buf.find('\n')) != std::string::npos) {
                std::string line = buf.substr(0, pos); buf.erase(0, pos + 1);
                while (!line.empty() && (line.back() == '\r' || line.back() == ' ')) line.pop_back();
                std::string out; bool has = true;
                if (!line.empty() && line[0] == '!') out = control(b, core, line, quit); else out = core.handle(line, has);
                if (has) { out += "\n"; send(cl, out.data(), out.size(), MSG_NOSIGNAL); }
            }
            if (buf.size() > 4096) buf.clear();                         // ligne démesurée : on jette
            if (cl >= 0 && b.now_ms() - last_rx > CLIENT_IDLE_MS) { close(cl); cl = -1; core.client_disconnected(); }
        }
        core.tick();
        usleep(2000);
    }
    return 0;
}
