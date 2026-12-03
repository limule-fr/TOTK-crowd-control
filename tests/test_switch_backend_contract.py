"""Static regression checks for the Switch-only Atmosphere/libnx boundary."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "switch" / "sysmodule" / "source"


class SwitchBackendContractTests(unittest.TestCase):
    def test_dmnt_client_uses_atmosphere_service_command_ids(self):
        source = (SRC / "dmntcht_compat.cpp").read_text()
        for command in ("65000", "65002", "65003", "65102", "65103"):
            self.assertIn(command, source)
        self.assertIn('smGetService(&g_dmntcht_service, "dmnt:cht")', source)

    def test_metadata_uses_current_address_space_field(self):
        header = (SRC / "dmntcht_compat.hpp").read_text()
        backend = (SRC / "backend_switch.hpp").read_text()
        self.assertIn("address_space_extents", header)
        self.assertIn("md.address_space_extents", backend)
        self.assertNotIn("md.aslr_extents", backend)

    def test_extent_assignment_is_fieldwise(self):
        backend = (SRC / "backend_switch.hpp").read_text()
        self.assertIn("o.main.base =", backend)
        self.assertIn("o.heap.size =", backend)
        self.assertNotIn("o.main = {", backend)

    def test_network_byte_order_header_is_explicit(self):
        main = (SRC / "main.cpp").read_text()
        self.assertIn("#include <arpa/inet.h>", main)

    def test_host_stub_does_not_claim_dmnt_is_part_of_libnx(self):
        stub = (ROOT / "switch" / "sysmodule" / "host" / "stubs" / "switch.h").read_text()
        self.assertNotIn("dmntchtInitialize", stub)
        self.assertNotIn("DmntCheatProcessMetadata", stub)


if __name__ == "__main__":
    unittest.main()
