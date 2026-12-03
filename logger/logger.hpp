#pragma once

#include <switch.h>
#include <cstdint>

namespace cc::log {

enum class Level : uint8_t {
    Debug,
    Info,
    Warning,
    Error,
    Critical
};

// Call after the sysmodule has initialized libnx FS and mounted SDMC.
// The logger does not mount/unmount SDMC itself, avoiding conflicts with
// an existing filesystem owner in the sysmodule.
bool initialize();
void shutdown();

void write(Level level, const char* component, const char* format, ...)
    __attribute__((format(printf, 3, 4)));

void writeResult(Level level, const char* component, const char* operation, Result result);

// Persist a short, fixed-size breadcrumb describing the last known execution
// stage. Call at important boundaries, not in tight loops.
void breadcrumb(const char* stage);

// Convenience macros.
#define CC_LOG_DEBUG(component, ...) \
    ::cc::log::write(::cc::log::Level::Debug, component, __VA_ARGS__)
#define CC_LOG_INFO(component, ...) \
    ::cc::log::write(::cc::log::Level::Info, component, __VA_ARGS__)
#define CC_LOG_WARN(component, ...) \
    ::cc::log::write(::cc::log::Level::Warning, component, __VA_ARGS__)
#define CC_LOG_ERROR(component, ...) \
    ::cc::log::write(::cc::log::Level::Error, component, __VA_ARGS__)
#define CC_LOG_CRITICAL(component, ...) \
    ::cc::log::write(::cc::log::Level::Critical, component, __VA_ARGS__)
#define CC_LOG_RESULT(level, component, operation, result) \
    ::cc::log::writeResult(level, component, operation, result)

} // namespace cc::log
