"""Firmware 1.x to 3.x: addresses from Prime/STUDIO's map (Centrale5.dll)."""
from inim.prime.native import peripherals as per
from inim.prime.native.models.thermostats import keypad_temperature_address, parse_keypad_temperature


def test_masks_follow_one_another():
    for base in (lambda a: a[0], lambda a: a[1][0], lambda a: a[1][1]):
        table = per.PERIPHERAL_ADDRESSES["2"]
        at = base(table["reader"])
        for kind in ("reader", "expansion", "keypad", "siren", "nexus"):
            assert base(table[kind]) == at, kind
            at += per.mask_size("2", kind)
    # the same rule gives the 4.x and 5.x addresses read on real panels
    for major in ("4", "5"):
        table = per.PERIPHERAL_ADDRESSES[major]
        at = table["reader"][0]
        for kind in ("reader", "expansion", "keypad", "siren", "nexus"):
            assert table[kind][0] == at, kind
            at += per.mask_size(major, kind)


def test_missing_and_tampered_do_not_overlap():
    last = max(a[1][1] + per.mask_size("2", k) for k, a in per.PERIPHERAL_ADDRESSES["2"].items())
    assert last <= per.PERIPHERAL_ADDRESSES["2"]["reader"][1][0]


def test_keypad_temperature():
    assert keypad_temperature_address(1) == 0x01010000075A
    assert parse_keypad_temperature(b"\xd7\x00") == 21.5
    assert parse_keypad_temperature(b"\xff\xff") is None
