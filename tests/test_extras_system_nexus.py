from inim.prime.native.extras import parse_system_extras

# PR060 fw 5.00, system status with the Nexus closed and with its tamper open
CLOSED = bytes.fromhex(
    "f2ffffff000100000000008 01d000298000000008a0088008a00"
    "8a008a008a0000000c00060042000000000000000000000000ffffffffffff".replace(" ", ""))
OPEN = bytes.fromhex(
    "f2ffffff004100000000008 01d000298020000008a0088008a00"
    "8a008a008a0006000c000c0054000000000000000000000000ffffffffffff".replace(" ", ""))


def test_nexus_tamper():
    assert parse_system_extras(CLOSED)[1]["tamper_nexus"] is False
    flags = parse_system_extras(OPEN)[1]
    assert flags["tamper_nexus"] is True
    assert not flags["tamper_keypads"] and not flags["tamper_expansions"]
