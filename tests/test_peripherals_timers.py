"""Peripherals and timers: decoding checked on answers of real panels."""
from inim.prime.native import peripherals as per
from inim.prime.native import timers


def test_probe_info_firmware_and_voltage():
    # temperature probes of a PR060 (firmware 5.00), Prime/STUDIO: 13.92 V
    assert per.parse_info(bytes.fromhex("7503312e313029"), "probe") == ("1.10", 13.92)
    assert per.mask_indexes(bytes.fromhex("1600")) == [2, 3, 5]


def test_keypad_info_firmware_5():
    firmware, voltage = per.parse_info(bytes.fromhex("d802352e323013"), "keypad")
    assert firmware == "5.20" and voltage is not None


def test_addresses_per_firmware():
    assert per.PERIPHERAL_ADDRESSES["5"]["probe"][0] == 0x43
    assert per.PERIPHERAL_ADDRESSES["4"]["probe"][0] == 0x26B
    assert per.info_address(0x0B, 2) == 0xB0200002000


def test_siren_status_bits():
    assert per.parse_siren_status(bytes.fromhex("0808")) == {
        "alarm": False, "fault": False, "input": True, "led": True,
    }


def test_timer_exceptions_round_trip():
    data = timers.build_exceptions([("24/12", "26/12", "08:00", "20:30")])
    record = bytes(timers.TIMER_EXCEPTIONS_OFFSET) + data
    assert timers.parse_exceptions(record) == (("24/12", "26/12", "08:00", "20:30"),)


def test_timer_program_day_slots():
    record = bytearray(b"\xff" * timers.TIMER_PROGRAM_SIZE)
    # Monday: 07:30-08:15
    o = timers.day_offset(0)
    record[o:o + 8] = bytes([7, 0xFF, 8, 0xFF, 30, 0xFF, 15, 0xFF])
    astro = (100000).to_bytes(4, "little", signed=True) * 2
    days, sun, exceptions = timers.parse_timer_program(bytes(record), astro)[0]
    assert days[0] == (("07:30", "08:15"),)
    assert sun is None and exceptions == ()
