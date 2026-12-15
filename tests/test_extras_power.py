"""Battery lights of the power answer (PR060 5.00, against Prime/STUDIO's Power page)."""
from inim.prime.native.extras import parse_power_flags


def _power(hexstr):
    return bytes.fromhex(hexstr.replace(" ", ""))


NORMAL = _power("ce ff ff ff fb 04 24 00 20 00 ff ff 7c 02 88 00 00 00 50 00 f2 00 8a 00 89 00 00 00 00 03 9f 06 00 00 00 00 8a 00 8a 00 8a 00 8a 00 00 00 00 00 00 00 27 00")
INEFFICIENT = _power("ce ff ff ff fb 04 23 00 1f 00 ff ff 00 00 88 00 00 00 00 00 f2 00 8a 00 89 00 00 02 00 23 f1 05 00 00 00 80 8a 00 8a 00 8a 00 8a 00 00 00 00 00 00 00 2d 00")
MISSING = _power("ce ff ff ff fb 04 1f 00 1c 00 ff ff 00 00 88 00 00 00 00 00 f2 00 8a 00 89 00 00 08 00 23 f0 05 04 00 00 00 8a 00 8a 00 8a 00 8a 00 00 00 00 00 00 00 33 00")


def test_battery_lights():
    assert parse_power_flags(NORMAL) == {"battery_inefficient": False, "battery_disconnected": False}
    assert parse_power_flags(INEFFICIENT) == {"battery_inefficient": True, "battery_disconnected": False}
    assert parse_power_flags(MISSING) == {"battery_inefficient": False, "battery_disconnected": True}
    assert parse_power_flags(bytes(10)) == {}
