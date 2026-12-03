#include "logger.hpp"

#include <cstdio>
#include <cstdarg>
#include <ctime>
#include <cstring>
#include <sys/stat.h>

namespace cc::log {
namespace {
constexpr const char* kRoot = "sdmc:/totk-crowd-control";
constexpr const char* kLogs = "sdmc:/totk-crowd-control/logs";
constexpr const char* kCurrent = "sdmc:/totk-crowd-control/logs/current.log";
constexpr const char* kPrevious = "sdmc:/totk-crowd-control/logs/previous.log";
constexpr const char* kCrash = "sdmc:/totk-crowd-control/logs/crash.log";
constexpr const char* kMarker = "sdmc:/totk-crowd-control/logs/session.active";
constexpr const char* kBreadcrumb = "sdmc:/totk-crowd-control/logs/last-stage.txt";

FILE* g_file = nullptr;
bool g_ready = false;

const char* levelName(Level level) {
    switch (level) {
        case Level::Debug: return "DEBUG";
        case Level::Info: return "INFO";
        case Level::Warning: return "WARN";
        case Level::Error: return "ERROR";
        case Level::Critical: return "CRITICAL";
        default: return "UNKNOWN";
    }
}

void moveFile(const char* from, const char* to) {
    std::remove(to);
    std::rename(from, to);
}

void appendStartupCrashNotice() {
    FILE* marker = std::fopen(kMarker, "rb");
    if (!marker) return;
    std::fclose(marker);

    FILE* out = std::fopen(kCrash, "ab");
    if (!out) return;

    std::fprintf(out, "\n[RECOVERY] Previous session did not write a clean-shutdown marker.\n");
    FILE* stage = std::fopen(kBreadcrumb, "rb");
    if (stage) {
        char buffer[160] = {};
        const size_t n = std::fread(buffer, 1, sizeof(buffer) - 1, stage);
        buffer[n] = '\0';
        std::fprintf(out, "[RECOVERY] Last recorded stage: %s\n", buffer);
        std::fclose(stage);
    } else {
        std::fprintf(out, "[RECOVERY] No breadcrumb was available.\n");
    }
    std::fprintf(out, "[RECOVERY] This indicates an unclean stop, not proof of a crash or its cause.\n");
    std::fclose(out);
}

void timestamp(char* out, size_t size) {
    const std::time_t now = std::time(nullptr);
    std::tm tmValue{};
    if (now != static_cast<std::time_t>(-1)) {
        localtime_r(&now, &tmValue);
        if (std::strftime(out, size, "%Y-%m-%d %H:%M:%S", &tmValue) > 0) return;
    }
    std::snprintf(out, size, "uptime/clock-unavailable");
}
} // namespace

bool initialize() {
    if (g_ready) return true;

    // SDMC must already be mounted by the host sysmodule.
    mkdir(kRoot, 0777);
    mkdir(kLogs, 0777);

    appendStartupCrashNotice();
    moveFile(kCurrent, kPrevious);

    g_file = std::fopen(kCurrent, "ab");
    if (!g_file) return false;

    // Create marker before normal work begins. It is removed only on clean shutdown.
    FILE* marker = std::fopen(kMarker, "wb");
    if (marker) {
        std::fputs("session-active\n", marker);
        std::fflush(marker);
        std::fclose(marker);
    }

    g_ready = true;
    write(Level::Info, "LOGGER", "Logger initialized; SDMC is available.");
    return true;
}

void shutdown() {
    if (g_file) {
        write(Level::Info, "LOGGER", "Clean shutdown requested.");
        std::fflush(g_file);
        std::fclose(g_file);
        g_file = nullptr;
    }
    g_ready = false;
    // Removing the marker means this process reached its orderly shutdown path.
    std::remove(kMarker);
}

void write(Level level, const char* component, const char* format, ...) {
    if (!g_ready || !g_file || !format) return;

    char timeBuffer[32] = {};
    timestamp(timeBuffer, sizeof(timeBuffer));

    std::fprintf(g_file, "[%s] [%s] [%s] ",
                 timeBuffer, levelName(level), component ? component : "CORE");

    va_list args;
    va_start(args, format);
    std::vfprintf(g_file, format, args);
    va_end(args);

    std::fputc('\n', g_file);
    std::fflush(g_file);
}

void writeResult(Level level, const char* component, const char* operation, Result result) {
    write(level, component, "%s returned Result 0x%08lX",
          operation ? operation : "operation",
          static_cast<unsigned long>(result));
}

void breadcrumb(const char* stage) {
    if (!g_ready || !stage) return;
    FILE* out = std::fopen(kBreadcrumb, "wb");
    if (!out) {
        write(Level::Warning, "LOGGER", "Could not update breadcrumb.");
        return;
    }
    std::fprintf(out, "%s\n", stage);
    std::fflush(out);
    std::fclose(out);
    write(Level::Debug, "BREADCRUMB", "%s", stage);
}

} // namespace cc::log
