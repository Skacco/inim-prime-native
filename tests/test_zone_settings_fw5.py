from inim.prime.native.const import Address
from inim.prime.native.operations.zones.get_zone_settings import (
    ZONE_SETTINGS_ADDRESS_FW5, _decode_partitions, zone_settings_base,
)

# Prime060 5.00, zones 0-3 from 0x1408B920: Garage, Garage, Garage, Piano Terra
RECORDS = bytes.fromhex(
    "01000000010000 0f141e01 01000000000000 0f141e01 01000000010000 0f141e01 02000000000000 0f141e01".replace(" ", ""))


def test_base_by_firmware():
    assert zone_settings_base("5.00") == ZONE_SETTINGS_ADDRESS_FW5 == 336116000
    assert zone_settings_base("4.07") == Address.ZONE_SETTINGS
    assert zone_settings_base(None) == Address.ZONE_SETTINGS


def test_records_fw5():
    masks = [_decode_partitions(RECORDS[i * 11:i * 11 + 11]) for i in range(4)]
    assert masks == [frozenset({0}), frozenset({0}), frozenset({0}), frozenset({1})]
