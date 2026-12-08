// TOTK Crowd Control - shared teleport-event policy
// Header-only C++17. No platform, emulator, libnx, graphics, or network dependencies.
#pragma once

#include <cstdint>
#include <string>

namespace totkcc {

class TeleportEventCore {
public:
    static constexpr std::uint32_t kDefaultChancePerThousand = 1; // 0.1% = 1 / 1000
    static constexpr std::uint64_t kMaxOverlayDurationMs = 5000;

    enum class Result {
        NoTrigger,
        RandomTriggered,
        ForcedTriggered,
        SuppressedWhileActive,
        InvalidRoll
    };

    explicit TeleportEventCore(std::string owner_twitch_user_id)
        : owner_id_(is_numeric_id(owner_twitch_user_id) ? owner_twitch_user_id : std::string()) {}

    // Accept only the exact command from the configured numeric Twitch user ID.
    // Repeating the command while already armed leaves it armed for one next TP.
    bool on_chat_command(const std::string& twitch_user_id, const std::string& command) {
        if (owner_id_.empty() || twitch_user_id != owner_id_ || command != "!nexttp") {
            return false;
        }
        force_next_teleport_ = true;
        return true;
    }

    // This is the ONLY entry point that can trigger the event.
    // The platform adapter must call it only after confirming a successful in-game teleport.
    // roll must be uniformly sampled in [0, 999] by the adapter.
    Result on_teleport_succeeded(std::uint64_t now_ms, std::uint32_t roll) {
        tick(now_ms);

        if (roll >= 1000) {
            return Result::InvalidRoll;
        }

        const bool forced = force_next_teleport_;
        force_next_teleport_ = false; // one-shot is consumed by this TP, whether it displays or not

        const bool should_trigger = forced || roll < kDefaultChancePerThousand;
        if (!should_trigger) {
            return Result::NoTrigger;
        }

        // Never stack or extend the five-second maximum with overlapping teleports.
        if (overlay_active_) {
            return Result::SuppressedWhileActive;
        }

        overlay_active_ = true;
        overlay_started_ms_ = now_ms;
        overlay_ends_ms_ = now_ms + kMaxOverlayDurationMs;
        return forced ? Result::ForcedTriggered : Result::RandomTriggered;
    }

    // Call from the platform's normal update loop. Returns true exactly once when
    // an active overlay expires and must be hidden.
    bool tick(std::uint64_t now_ms) {
        if (!overlay_active_ || now_ms < overlay_ends_ms_) {
            return false;
        }
        overlay_active_ = false;
        overlay_started_ms_ = 0;
        overlay_ends_ms_ = 0;
        return true;
    }

    bool overlay_active(std::uint64_t now_ms) const {
        return overlay_active_ && now_ms < overlay_ends_ms_;
    }

    std::uint64_t overlay_remaining_ms(std::uint64_t now_ms) const {
        if (!overlay_active(now_ms)) {
            return 0;
        }
        return overlay_ends_ms_ - now_ms;
    }

    bool force_armed() const { return force_next_teleport_; }
    bool owner_configured() const { return !owner_id_.empty(); }

private:
    static bool is_numeric_id(const std::string& value) {
        if (value.empty()) return false;
        for (char c : value) {
            if (c < '0' || c > '9') return false;
        }
        return true;
    }

    std::string owner_id_;
    bool force_next_teleport_ = false;
    bool overlay_active_ = false;
    std::uint64_t overlay_started_ms_ = 0;
    std::uint64_t overlay_ends_ms_ = 0;
};

} // namespace totkcc
