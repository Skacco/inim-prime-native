import asyncio

import pytest

from inim.prime.native import climate, icons


def test_round_trip_and_layout():
    rows = ["." * 20 for _ in range(16)]
    rows[0] = "#" + "." * 19        # top-left pixel
    rows[15] = "." * 19 + "#"       # bottom-right pixel
    rows[8] = "##" + "." * 18       # first row of the second page
    icon = icons.icon_from_text(rows)
    raw = icons.encode_icon(icon)
    assert len(raw) == 42 and raw[:2] == b"\x10\x14"
    assert raw[2] == 0x01            # column 0, page 0, bit 0
    assert raw[22] == 0x01 and raw[23] == 0x01   # columns 0 and 1, page 1, bit 0 (row 8)
    assert raw[41] == 0x80           # column 19, page 1, bit 7 (row 15)
    assert icons.parse_icon(raw) == icon
    assert icons.icon_to_text(icons.parse_icon(raw)) == rows
    assert icons.parse_icon(b"\xff" * 42) is None
    with pytest.raises(ValueError):
        icons.encode_icon([[0] * 20] * 15)


def test_table_address():
    table = bytearray(icons.icon_address_table_length())
    table[0x10 + 4 * 43:] = (0x14030000).to_bytes(4, "little")
    assert icons.icon_table_address(bytes(table)) == 0x14030000
    assert icons.icon_address(0x14030000, 2) == 0x1403002A
    with pytest.raises(ValueError):
        icons.icon_address(0x14030000, 81)


def test_client_icons():
    from inim.prime.native.client import Client
    memory = {}
    for i, b in enumerate((0x14030000).to_bytes(4, "little")):
        memory[climate.ADDRESS_TABLE + 0x10 + 4 * 43 + i] = b
    blank = icons.encode_icon([[0] * 20] * 16)
    for n in range(80):
        for i, b in enumerate(blank):
            memory[0x14030000 + n * 42 + i] = b

    class P:
        async def read_memory(self, address, length):
            return bytes(memory.get(address + i, 0xFF) for i in range(length))

        async def write_memory(self, address, data):
            for i, b in enumerate(data):
                memory[address + i] = b

    client = Client("127.0.0.1", "pw", use_outer_frame = False)
    client._protocol = P()

    async def run():
        assert len(await client.get_icons()) == 80
        drawn = [[1] * 20] + [[0] * 20] * 15
        icon = await client.set_icon(5, drawn)
        assert icon[0] == (True,) * 20 and not any(icon[1])
        assert (await client.get_icons())[5] == icon
    asyncio.run(run())


def test_icon_users():
    rec = lambda icon: bytes(16) + bytes([icon, 0x20, 0])
    raw = rec(0x24) + rec(0x00) + rec(0x27)
    assert icons.scenario_icons(raw, [1, 2, 3]) == {1: 37, 2: 1, 3: 40}
    on = bytes([4] * 7 + [42] + [4] * 3)
    off = bytes([5] * 7 + [41] + [0xFF] * 3)
    assert icons.output_icons(on, off, [7, 10]) == {7: (43, 42), 10: (5, None)}
    users = icons.icon_users({1: 37}, {7: (43, 42), 10: (5, None)})
    assert users == {37: [("scenario", 1)], 43: [("output_on", 7)], 42: [("output_off", 7)], 5: [("output_on", 10)]}


def test_shortcut_icons():
    # a 5.00 PR060's table (Prime/STUDIO "associazione macro icona"): 38 bytes
    raw = bytes(range(15)) + bytes([0x30]) + bytes(range(16, 36)) + bytes([0x2F, 0x31])
    icons_by_shortcut = icons.shortcut_icons(raw)
    assert len(icons_by_shortcut) == 38 and icons_by_shortcut[1] == 1 and icons_by_shortcut[16] == 49
    assert icons_by_shortcut[37] == 48 and icons_by_shortcut[38] == 50
    users = icons.icon_users({}, {}, {16: 49})
    assert users == {49: [("shortcut", 16)]}
