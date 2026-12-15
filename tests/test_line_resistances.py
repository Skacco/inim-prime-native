"""Zone line resistances: memory layout, parsing and line state.

Values from a Prime120 4.07 (Prime/STUDIO "Tempo reale" captures and reads):
Vol.garage on Centrale T01 read 3.54 kΩ, Fin.bagno PT on Espans. 06 T04 0.00 kΩ.
"""
from inim.prime.native.models.line_resistances import (
    BalanceType,
    LINE_SETTINGS_ADDRESS,
    LineSetting,
    LineState,
    expansion_resistances_address,
    line_settings_address,
    line_states,
    parse_line_setting,
    parse_resistances,
    resistance_reads,
    terminal_label,
    terminal_location,
)

THRESHOLDS = bytes([0x10, 0x38, 0x5B, 0x7D, 0xB4])   # 1.6 5.6 9.1 12.5 18.0 kΩ


def _setting(balance: int) -> LineSetting:
    return LineSetting(0, (1600, 5600, 9100, 12500, 18000), balance)


def test_addresses_match_the_capture():
    # thresholds of zone 0 read at 0x140704F8, right before the zone settings
    assert LINE_SETTINGS_ADDRESS == 0x140704F8
    assert line_settings_address(1) == 0x14070504
    # Fin.bagno PT, Espans. 06 T04: Prime/STUDIO read 0x0206_0000041C
    assert expansion_resistances_address(6) + 3 * 2 == 0x0206_0000041C


def test_terminal_locations_from_zone_ids():
    assert terminal_location(0) == (0, 1)
    assert terminal_label(0) == "Centrale T01"
    assert terminal_label(9) == "Centrale T10"
    assert terminal_label(10) == "Espans. 01 T01"
    assert terminal_label(38) == "Espans. 06 T04"      # Fin.bagno PT
    assert terminal_label(41) == "Espans. 07 T02"      # Fin.magazz.lavan
    assert terminal_location(510) is None              # radio zone


def test_one_read_per_device():
    reads = resistance_reads([0, 3, 15, 38, 39, 510])
    assert reads == {
        0: (0x10089E44, 8),                           # T01..T04
        2: (expansion_resistances_address(2), 10),
        6: (expansion_resistances_address(6), 10),
        -1: (0x0101_000004C4, 4),                     # 510: Tastiera 01 T01
    }


def test_parse_resistances():
    panel = bytes.fromhex("6201600100000000")      # 3.54 kΩ, 3.52 kΩ, 0, 0
    assert parse_resistances(0, panel) == {0: 3540, 1: 3520, 2: 0, 3: 0}
    exp6 = bytes.fromhex("0000941100000000" + "9411")   # T02 and T05 at 45.00
    assert parse_resistances(6, exp6) == {35: 0, 36: 45000, 37: 0, 38: 0, 39: 45000}


def test_parse_line_setting():
    setting = parse_line_setting(0, THRESHOLDS + bytes([3, 0x12, 0x12, 0x12, 0, 0, 0]))
    assert setting.thresholds_ohm == (1600, 5600, 9100, 12500, 18000)
    assert setting.balance == BalanceType.DOUBLE
    assert setting.balance_label == "Doppio bilanciamento"
    assert setting.thresholds_kohm == [1.6, 5.6, 9.1, 12.5, 18.0]


def test_unrecognised_record_is_refused():
    assert parse_line_setting(0, bytes(12)) is None                          # all zeros
    assert parse_line_setting(0, bytes([0xB4, 0x7D, 0x5B, 0x38, 0x10, 1]) + bytes(6)) is None
    assert parse_line_setting(0, THRESHOLDS + bytes([9]) + bytes(6)) is None  # unknown type
    assert parse_line_setting(0, THRESHOLDS) is None                         # short


def test_normally_closed():
    nc = _setting(BalanceType.NORMALLY_CLOSED)
    assert line_states(nc, 0) == (LineState.STANDBY, None)
    assert line_states(nc, 120) == (LineState.STANDBY, None)
    assert line_states(nc, 45000) == (LineState.OPEN, None)


def test_double_balancing():
    double = _setting(BalanceType.DOUBLE)
    assert line_states(double, 0) == (LineState.SHORT, None)
    assert line_states(double, 3540) == (LineState.STANDBY, None)    # Vol.garage at rest
    assert line_states(double, 6750) == (LineState.ALARM, None)      # Vol.soggiorno, someone walking
    assert line_states(double, 450000) == (LineState.CUT, None)


def test_double_zone():
    dz = _setting(BalanceType.DOUBLE_ZONE)
    assert line_states(dz, 10) == (LineState.STANDBY, LineState.STANDBY)   # Porta casetta
    assert line_states(dz, 3900) == (LineState.ALARM, LineState.STANDBY)
    assert line_states(dz, 6800) == (LineState.STANDBY, LineState.ALARM)
    assert line_states(dz, 10700) == (LineState.ALARM, LineState.ALARM)
    assert line_states(dz, 45000) == (LineState.TAMPER, LineState.TAMPER)


def test_double_zone_eol():
    eol = _setting(BalanceType.DOUBLE_ZONE_EOL)
    assert line_states(eol, 0) == (LineState.SHORT, LineState.SHORT)
    assert line_states(eol, 3840) == (LineState.STANDBY, LineState.STANDBY)   # Est.bici
    assert line_states(eol, 7800) == (LineState.ALARM, LineState.STANDBY)
    assert line_states(eol, 10700) == (LineState.STANDBY, LineState.ALARM)
    assert line_states(eol, 14600) == (LineState.ALARM, LineState.ALARM)
    assert line_states(eol, 45000) == (LineState.CUT, LineState.CUT)


def test_normally_open():
    no = _setting(BalanceType.NORMALLY_OPEN)
    assert line_states(no, 0) == (LineState.ALARM, None)          # contact closed
    assert line_states(no, 450000) == (LineState.STANDBY, None)   # contact open



def test_open_line_at_full_scale():
    from inim.prime.native.models.line_resistances import TerminalLine
    nc = _setting(BalanceType.NORMALLY_CLOSED)
    assert TerminalLine(6, nc, (6,), 450000).is_open        # panel full scale
    assert TerminalLine(39, nc, (39,), 45000).is_open       # expansion full scale
    assert TerminalLine(29, nc, (29,), 40380).is_open       # Esp.05 / 07 full scale
    assert not TerminalLine(0, nc, (0,), 18000).is_open
    assert not TerminalLine(0, nc, (0,), None).is_open


# ── Reads: one stable read of the line records, one read per device ──────
import asyncio

import inim.prime.native.operations.terminals.get_terminal_resistances as gtr
from inim.prime.native.operations.terminals.get_terminal_resistances import (
    get_line_settings,
    get_terminal_resistances,
)


def _reader(memory):
    reads = []

    async def read(address, length):
        reads.append((address, length))
        for start, data in memory.items():
            if start <= address < start + len(data):
                chunk = data[address - start:address - start + length]
                return chunk + bytes(length - len(chunk))
        return bytes(length)
    return read, reads


def test_get_line_settings_and_resistances(monkeypatch):
    async def _no_sleep(_):
        return None
    monkeypatch.setattr(gtr, "_sleep", _no_sleep)
    records = b"".join(
        THRESHOLDS + bytes([{0: 3, 15: 4}.get(t, 1), 0x12, 0x12, 0x12, 0, 0, 0]) for t in range(39)
    )
    read, reads = _reader({
        LINE_SETTINGS_ADDRESS: records,
        0x10089E44: bytes.fromhex("6201"),
        expansion_resistances_address(2): bytes.fromhex("0100000094110000" "9411"),
        expansion_resistances_address(6): bytes.fromhex("0000941100000000" "9411"),
    })
    settings = asyncio.run(get_line_settings(read, [0, 15, 38, 510]))
    assert set(settings) == {0, 15, 38}                       # 510: radio zone
    assert settings[0].balance == BalanceType.DOUBLE
    assert settings[15].balance == BalanceType.DOUBLE_ZONE

    reads.clear()
    ohms = asyncio.run(get_terminal_resistances(read, [0, 15, 38]))
    assert ohms == {0: 3540, 15: 10, 38: 0}
    assert reads == [
        (0x10089E44, 2),
        (expansion_resistances_address(2), 10),
        (expansion_resistances_address(6), 10),
    ]


def test_unknown_layout_gives_nothing(monkeypatch):
    async def _no_sleep(_):
        return None
    monkeypatch.setattr(gtr, "_sleep", _no_sleep)
    read, _ = _reader({})
    assert asyncio.run(get_line_settings(read, [0, 1, 2])) == {}


def test_line_settings_base_by_firmware():
    from inim.prime.native.models.line_resistances import (
        LINE_SETTINGS_ADDRESS_FW5,
        line_settings_base,
    )
    assert line_settings_base("4.07") == LINE_SETTINGS_ADDRESS == 0x140704F8
    assert line_settings_base(None) == LINE_SETTINGS_ADDRESS
    assert line_settings_base("5.00") == LINE_SETTINGS_ADDRESS_FW5 == 0x14087294


def test_firmware_5_records(monkeypatch):
    """Records read on a Prime 5.00 (terminals 17..24)."""
    async def _no_sleep(_):
        return None
    monkeypatch.setattr(gtr, "_sleep", _no_sleep)
    from inim.prime.native.models.line_resistances import LINE_SETTINGS_ADDRESS_FW5
    records = bytes(17 * 12) + bytes.fromhex(
        "10385b7db4021212120000 00"
        "10385b7db404000000000003"
        "10385b7db404000000000003"
        "10385b7db403121212000000"
        "10385b7db401000000001001"
        "10385b7db40100000 01e0201".replace(" ", "")
        + "10385b7db400121212000000"
        "10385b7db400121212000004".replace(" ", "")
    )
    read, _ = _reader({LINE_SETTINGS_ADDRESS_FW5: records})
    settings = asyncio.run(get_line_settings(read, range(17, 25), LINE_SETTINGS_ADDRESS_FW5))
    assert {t: s.balance for t, s in settings.items()} == {
        17: BalanceType.SINGLE, 18: BalanceType.DOUBLE_ZONE, 19: BalanceType.DOUBLE_ZONE,
        20: BalanceType.DOUBLE, 21: BalanceType.NORMALLY_CLOSED, 22: BalanceType.NORMALLY_CLOSED,
        23: BalanceType.NORMALLY_OPEN, 24: BalanceType.NORMALLY_OPEN,
    }


def test_panel_resistances_on_firmware_5():
    from inim.prime.native.models.line_resistances import panel_resistances_address
    assert panel_resistances_address("4.07") == 0x10089E44
    assert panel_resistances_address("5.00") == 0x10089EC4
    # read on a 5.00: T01 3.46 kΩ, T02 3.41 kΩ, T03 open
    read, reads = _reader({0x10089EC4: bytes.fromhex("5a015501c8af")})
    ohms = asyncio.run(get_terminal_resistances(read, [0, 1, 2], 0x10089EC4))
    assert ohms == {0: 3460, 1: 3410, 2: 450000}


def test_single_balancing():
    from inim.prime.native.models.line_resistances import LineSetting, line_states
    # Bilanciato + Zona generica with these thresholds, a 6K8 at rest
    setting = LineSetting(13, (100, 6500, 9100, 12500, 18000), BalanceType.SINGLE)
    assert line_states(setting, 6800) == (LineState.STANDBY, None)
    assert line_states(setting, 0) == (LineState.SHORT, None)
    assert line_states(setting, 450000) == (LineState.OPEN, None)


def test_shutter_detector():
    from inim.prime.native.models.line_resistances import LineSetting, line_states, parse_line_setting
    # Francesco's TAPP. SALONE record (Bilanciato + Tapparella): 2.05 kΩ is rest
    setting = parse_line_setting(3, bytes.fromhex("01415b7db4029212120000 00".replace(" ", "")))
    assert setting.balance == BalanceType.SINGLE and setting.detector_label == "Tapparella"
    assert line_states(setting, 2050) == (LineState.STANDBY, None)
    assert line_states(setting, 50) == (LineState.SHORT, None)
    assert line_states(setting, 450000) == (LineState.TAMPER, None)
    generic = parse_line_setting(3, bytes.fromhex("10385b7db4021212120000 00".replace(" ", "")))
    assert generic.detector_label == "Zona generica"


def test_keypad_terminals():
    from inim.prime.native.models.line_resistances import keypad_location, is_wired_terminal
    # PR120 4.07: Basculante on Tastiera 01 T01 (zone 510), Prime/STUDIO's
    # "Tempo reale" reads 2 bytes at (0x0101 << 32) | 0x4C4
    assert keypad_location(510) == (1, 1) and keypad_location(514) == (3, 1)
    assert terminal_label(510) == "Tastiera 01 T01" and terminal_label(513) == "Tastiera 02 T02"
    assert terminal_location(510) is None and is_wired_terminal(510)
    assert not is_wired_terminal(570)                      # virtual terminals: no line
    reads = resistance_reads([0, 510, 512])
    assert reads[-1] == (0x0101_000004C4, 4) and reads[-2] == (0x0102_000004C4, 4)
    assert list(reads) == [0, -1, -2]
    assert parse_resistances(-1, bytes([2, 0, 0x5E, 0x01])) == {510: 20, 511: 3500}
