"""Wireless devices on a Prime 5.00 (Prime/STUDIO captures of Giovanni's panel)."""
import asyncio

from inim.prime.native.models.radio import RADIO_DEVICES_ADDRESS_FW5, parse_radio_devices, radio_devices_address
from inim.prime.native.operations.radio.get_radio import get_radio_status

TABLE = bytes.fromhex(
    "b0b1e3093201001e14011e40070000100241c9fd5b095510385b0955ffff000000000000000000000000000000000000000000000000000006ffffffffffffff00"
    "f06e230c3201001e14011e40000000111e0110385b095510385b0955ffff000000000000000000000000000000000000000000000000000001ffffffffffffff01"
    "f080b60c3201001e14011e40000000141e0110385b095510385b0955ffff000000000000000000000000000000000000000000000000000002ffffffffffffff02"
    "f080990c3201001e14011e40000000140141c9fd5b095510385b0955ffff000000000000000000000000000000000000000000000000000003ffffffffffffff03"
    "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff0000000000000000000000000000000000000000000000000000ffffffffffffffff04"
    "f0953b0c3201001e0000004000000000000110385b010010385b0955ffff000000000000000000000000000000000000000000000000000005ffffffffffffff05"
    "41af24134132ff0000010001010001141e0110385b095510385b0955ffff000000000000000000000000000000000000000000000000000007ffffffffffffff06"
    "d006bc0e403203000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000003fbfbfbfbfbfb07"
) + bytes.fromhex("ff" * 65) * 42


def test_device_table():
    devices = parse_radio_devices(TABLE)
    assert {t: (d.serial, d.model) for t, d in devices.items()} == {
        16: ("B0B1E3", "DT200T"),   # TENDA INGRESSO
        11: ("F06E23", "UT100"),    # POGGIOLO EST
        12: ("F080B6", "UT100"),    # POGGIOLO SUD
        13: ("F08099", "UT100"),    # TERRAZZO
        15: ("F0953B", "UT100"),    # NORD
        17: ("41AF24", "MC300"),    # PORTA INGRESSO
    }                               # the SondaTem probe is not a zone
    assert radio_devices_address("5.00") == RADIO_DEVICES_ADDRESS_FW5
    assert radio_devices_address("4.07") == 0x14057BC4
    assert radio_devices_address("2.01") is None


def test_field_and_battery():
    memory = {
        (0x0201 << 32) | 0x40D: bytes.fromhex("2124252500"),
        (0x0201 << 32) | 0x443: bytes.fromhex("0064646400"),
        (0x0202 << 32) | 0x40D: bytes.fromhex("2625250000"),
        (0x0202 << 32) | 0x443: bytes.fromhex("6164640000"),
    }

    async def read(address, length):
        return memory[address][:length]

    status = asyncio.run(get_radio_status(read, [11, 12, 13, 15, 16, 17]))
    assert {t: (s.field, s.battery) for t, s in status.items()} == {
        11: (4, 100), 12: (5, 100), 13: (5, 100),
        15: (6, 97), 16: (5, 100), 17: (5, 100),
    }


def test_dedicated_outputs_by_firmware():
    from inim.prime.native.operations.outputs.const import (
        get_output_labels_address,
        get_output_terminal_ids_interval,
    )
    assert (get_output_terminal_ids_interval("4.07").start, get_output_terminal_ids_interval("4.07").end) == (1005, 1009)
    assert (get_output_terminal_ids_interval("5.00").start, get_output_terminal_ids_interval("5.00").end) == (1505, 1509)
    assert get_output_labels_address("4.07") is None
    assert get_output_labels_address("5.00") == 0x14041D30
