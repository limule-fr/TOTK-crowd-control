#include <cassert>
#include <cstdint>
#include <iostream>
#include "teleport_event.hpp"

using totkcc::TeleportEventCore;

int main() {
    TeleportEventCore core("123456789");

    // No command, no random hit: no event.
    assert(core.on_teleport_succeeded(1000, 1) == TeleportEventCore::Result::NoTrigger);
    assert(!core.overlay_active(1000));

    // The command is rejected for everyone except the configured numeric Twitch ID.
    assert(!core.on_chat_command("987654321", "!nexttp"));
    assert(!core.force_armed());
    assert(!core.on_chat_command("123456789", "!nexttp extra"));
    assert(core.on_chat_command("123456789", "!nexttp"));
    assert(core.force_armed());

    // Arming does not show anything. The next successful TP consumes it and triggers.
    assert(!core.overlay_active(2000));
    assert(core.on_teleport_succeeded(2000, 999) == TeleportEventCore::Result::ForcedTriggered);
    assert(!core.force_armed());
    assert(core.overlay_active(2000));
    assert(core.overlay_remaining_ms(2000) == 5000);
    assert(core.overlay_remaining_ms(6999) == 1);

    // Repeated TP while visible cannot extend the hard five-second deadline.
    assert(core.on_teleport_succeeded(3000, 0) == TeleportEventCore::Result::SuppressedWhileActive);
    assert(core.overlay_remaining_ms(3000) == 4000);

    // Expiration is exactly five seconds after first activation.
    assert(!core.tick(6999));
    assert(core.tick(7000));
    assert(!core.overlay_active(7000));
    assert(!core.tick(8000));

    // Normal probability: only roll 0/1000 triggers (one in a thousand).
    assert(core.on_teleport_succeeded(9000, 1) == TeleportEventCore::Result::NoTrigger);
    assert(core.on_teleport_succeeded(10000, 0) == TeleportEventCore::Result::RandomTriggered);
    assert(core.overlay_remaining_ms(10000) == 5000);
    assert(core.tick(15000));

    // A forced trigger is consumed by exactly one TP; later TPs return to 0.1%.
    assert(core.on_chat_command("123456789", "!nexttp"));
    assert(core.on_teleport_succeeded(16000, 999) == TeleportEventCore::Result::ForcedTriggered);
    assert(!core.force_armed());
    assert(core.tick(21000));
    assert(core.on_teleport_succeeded(22000, 999) == TeleportEventCore::Result::NoTrigger);

    // Invalid random values do not consume the one-shot.
    assert(core.on_chat_command("123456789", "!nexttp"));
    assert(core.on_teleport_succeeded(23000, 1000) == TeleportEventCore::Result::InvalidRoll);
    assert(core.force_armed());
    assert(core.on_teleport_succeeded(23001, 999) == TeleportEventCore::Result::ForcedTriggered);

    // An invalid owner ID disables privileged command handling.
    TeleportEventCore invalid_owner("limule_toukour");
    assert(!invalid_owner.owner_configured());
    assert(!invalid_owner.on_chat_command("limule_toukour", "!nexttp"));

    std::cout << "Tous les tests du coeur d'evenement sont passes.\\n";
    return 0;
}
