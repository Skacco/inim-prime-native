"""Zone line resistances (kΩ) and the line state worked out from the thresholds.

Pure functions and models (no I/O); the reads are in
operations/terminals/get_terminal_resistances.py. Found by decrypting the
Prime/STUDIO "Tempo reale" reads of a Prime120 4.07 and reading the panel
memory around the zone settings:

* the live resistance of each wired terminal is a uint16 LE in units of 10 Ω,
  in RAM: panel terminals T01..T10 from 0x10089E44, expansion NN terminals
  T01..T05 at (0x0200|NN)<<32 | 0x416 (the upper word addresses the expansion
  over the bus);
* each terminal zone (zone ids 0..1004) has a 12-byte record right before the
  zone settings table: the 5 thresholds (one byte each, 0.1 kΩ, ascending)
  followed by the balancing type, in the order of Prime/STUDIO's
  "Bilanciamento" list.

The line state follows the Inim installation manual (3K9 on zone 1, 6K8 on
zone 2, a further 3K9 as end of line) with the panel's own thresholds as the
band edges.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, IntEnum
from typing import Final

from inim.prime.native.const import Address

# ── Memory layout ───────────────────────────────────────────────────────────
LINE_RECORD_SIZE: Final[int] = 12
LINE_TERMINAL_ZONES: Final[int] = 1005          # zone ids 0..1004
LINE_SETTINGS_ADDRESS: Final[int] = Address.ZONE_SETTINGS - LINE_RECORD_SIZE * LINE_TERMINAL_ZONES
LINE_BALANCE_OFFSET: Final[int] = 5             # after the 5 thresholds
# Byte 6, top bits: Prime/STUDIO's "Tipo rivelatore". 0 = Zona Generica; 0x80
# = Tapparella (read on a 5.00: 0x92 on the shutter lines, 0x12 elsewhere);
# 0x40 = Inerziale is assumed (the other pulse-counting type, not read yet).
LINE_DETECTOR_OFFSET: Final[int] = 6
LINE_DETECTOR_MASK: Final[int] = 0xC0
DETECTOR_SHUTTER: Final[int] = 0x80
DETECTOR_INERTIAL: Final[int] = 0x40
DETECTOR_LABELS: Final[dict[int, str]] = {
    0: "Zona generica",
    DETECTOR_SHUTTER: "Tapparella",
    DETECTOR_INERTIAL: "Inerziale",
}

PANEL_RESISTANCES_ADDRESS: Final[int] = 0x10089E44
# Firmware 5 keeps the panel's own readings 0x80 bytes further on (read on a
# 5.00: 3.46 / 3.41 kΩ on T01/T02, 0x10089E44 reading zeros there); the
# expansions are read over the bus at the same addresses.
PANEL_RESISTANCES_ADDRESS_FW5: Final[int] = 0x10089EC4
PANEL_TERMINALS: Final[int] = 10
EXPANSION_RESISTANCES_OFFSET: Final[int] = 0x416
EXPANSION_TERMINALS: Final[int] = 5
EXPANSIONS_MAX: Final[int] = 40                 # wired expansions read at most
# Keypad terminals (zone ids 510.., 2 per keypad): read over the bus at
# (0x0100|KK)<<32 | 0x4C4, like the expansions (seen in Prime/STUDIO's
# "Tempo reale" of a keypad terminal, PR120 4.07: 2 bytes for keypad 1 T01).
KEYPAD_FIRST_TERMINAL: Final[int] = 510
KEYPAD_TERMINALS: Final[int] = 2
KEYPADS_MAX: Final[int] = 30
KEYPAD_RESISTANCES_OFFSET: Final[int] = 0x4C4
RESISTANCE_UNIT_OHM: Final[int] = 10

# An open line reads the board's full scale: 450 kΩ on the panel, 45 kΩ (about
# 40 kΩ on some expansions) elsewhere. No real line reads that much.
OPEN_LINE_OHM: Final[int] = 39000


class BalanceType(IntEnum):
    """Prime/STUDIO "Bilanciamento", same order as its list."""
    NORMALLY_OPEN = 0
    NORMALLY_CLOSED = 1
    SINGLE = 2                  # Prime/STUDIO "Bilanciato"
    DOUBLE = 3
    DOUBLE_ZONE = 4
    DOUBLE_ZONE_EOL = 5


BALANCE_LABELS: Final[dict[int, str]] = {
    BalanceType.NORMALLY_OPEN: "Normalmente aperto",
    BalanceType.NORMALLY_CLOSED: "Normalmente chiuso",
    BalanceType.SINGLE: "Singolo bilanciamento",
    BalanceType.DOUBLE: "Doppio bilanciamento",
    BalanceType.DOUBLE_ZONE: "Zona doppia",
    BalanceType.DOUBLE_ZONE_EOL: "Zona doppia con EOL",
}


class LineState(str, Enum):
    STANDBY = "riposo"
    ALARM = "allarme"
    OPEN = "aperto"             # normally closed contact open (or line cut)
    SHORT = "corto"             # tamper: short circuit
    CUT = "taglio"              # tamper: cut / open line
    TAMPER = "sabotaggio"       # double zone without EOL: cut and short look alike
    UNKNOWN = "sconosciuto"


@dataclass(frozen = True)
class LineSetting:
    zone_id: int
    thresholds_ohm: tuple[int, int, int, int, int]
    balance: int
    detector: int = 0          # LINE_DETECTOR_MASK bits of byte 6

    @property
    def detector_label(self) -> str:
        return DETECTOR_LABELS.get(self.detector, "Zona generica")

    @property
    def pulse_detector(self) -> bool:
        """Tapparella / Inerziale: the alarm comes from pulses, not from a band."""
        return self.detector != 0

    @property
    def balance_label(self) -> str:
        return BALANCE_LABELS.get(self.balance, f"Sconosciuto ({self.balance})")

    @property
    def thresholds_kohm(self) -> list[float]:
        return [t / 1000 for t in self.thresholds_ohm]


# ── Terminal <-> memory ─────────────────────────────────────────────────────
def terminal_location(terminal_id: int) -> tuple[int, int] | None:
    """(expansion, terminal) for a wired terminal: expansion 0 is the panel.

    Terminal ids are the zone ids of the first zones: 0..9 the panel's T01..T10,
    then 5 per expansion (Espans. 01 T01 = 10).
    """
    if 0 <= terminal_id < PANEL_TERMINALS:
        return 0, terminal_id + 1
    index = terminal_id - PANEL_TERMINALS
    expansion = index // EXPANSION_TERMINALS + 1
    if index < 0 or expansion > EXPANSIONS_MAX:
        return None
    return expansion, index % EXPANSION_TERMINALS + 1


def keypad_location(terminal_id: int) -> tuple[int, int] | None:
    """(keypad, terminal) for a keypad terminal (Tastiera 01 T01 = 510)."""
    index = terminal_id - KEYPAD_FIRST_TERMINAL
    keypad = index // KEYPAD_TERMINALS + 1
    if index < 0 or keypad > KEYPADS_MAX:
        return None
    return keypad, index % KEYPAD_TERMINALS + 1


def is_wired_terminal(terminal_id: int) -> bool:
    """A terminal with a line to read: the panel's, an expansion's or a keypad's."""
    return terminal_location(terminal_id) is not None or keypad_location(terminal_id) is not None


def terminal_label(terminal_id: int) -> str | None:
    if keypad := keypad_location(terminal_id):
        return f"Tastiera {keypad[0]:02} T{keypad[1]:02}"
    location = terminal_location(terminal_id)
    if location is None:
        return None
    expansion, terminal = location
    if expansion == 0:
        return f"Centrale T{terminal:02}"
    return f"Espans. {expansion:02} T{terminal:02}"


def expansion_resistances_address(expansion: int) -> int:
    return (0x0200 | expansion) << 32 | EXPANSION_RESISTANCES_OFFSET


def keypad_resistances_address(keypad: int) -> int:
    return (0x0100 | keypad) << 32 | KEYPAD_RESISTANCES_OFFSET


def panel_resistances_address(firmware: str | None) -> int:
    major, _, _ = (firmware or "").strip().partition(".")
    if major.isdigit() and int(major) >= 5:
        return PANEL_RESISTANCES_ADDRESS_FW5
    return PANEL_RESISTANCES_ADDRESS


def resistance_reads(
        terminal_ids,
        panel_address: int = PANEL_RESISTANCES_ADDRESS,
) -> dict[int, tuple[int, int]]:
    """One read per device: {expansion: (address, length)} (0 = the panel,
    -K = keypad K).

    The panel read covers T01 up to the last terminal needed; an expansion
    read covers its 5 terminals, a keypad's its 2.
    """
    reads: dict[int, tuple[int, int]] = {}
    panel_last = -1
    for terminal_id in terminal_ids:
        if keypad := keypad_location(terminal_id):
            reads[-keypad[0]] = (keypad_resistances_address(keypad[0]), KEYPAD_TERMINALS * 2)
            continue
        location = terminal_location(terminal_id)
        if location is None:
            continue
        expansion, terminal = location
        if expansion == 0:
            panel_last = max(panel_last, terminal)
        else:
            reads[expansion] = (expansion_resistances_address(expansion), EXPANSION_TERMINALS * 2)
    if panel_last > 0:
        reads[0] = (panel_address, panel_last * 2)
    return dict(sorted(reads.items(), key = lambda item: (item[0] < 0, abs(item[0]))))


def parse_resistances(expansion: int, data: bytes) -> dict[int, int]:
    """{terminal_id: ohm} from one device read (-K: keypad K)."""
    if expansion < 0:
        first = KEYPAD_FIRST_TERMINAL + (-expansion - 1) * KEYPAD_TERMINALS
    else:
        first = 0 if expansion == 0 else PANEL_TERMINALS + (expansion - 1) * EXPANSION_TERMINALS
    return {
        first + i: int.from_bytes(data[i * 2:i * 2 + 2], "little") * RESISTANCE_UNIT_OHM
        for i in range(len(data) // 2)
    }


# ── Thresholds and balancing ────────────────────────────────────────────────
# Firmware 5 keeps the same 12-byte records elsewhere: found on a Prime 5.00
# by matching its double-zone terminals (18, 19) with the two type-4 records.
LINE_SETTINGS_ADDRESS_FW5: Final[int] = 0x14087294


def line_settings_base(firmware: str | None) -> int:
    """Address of terminal 0's record for a firmware version ("4.07", "5.00").

    Unknown or unreadable versions get the firmware 4 address: a wrong guess
    only means the records don't parse and nothing is created.
    """
    major, _, _ = (firmware or "").strip().partition(".")
    if major.isdigit() and int(major) >= 5:
        return LINE_SETTINGS_ADDRESS_FW5
    return LINE_SETTINGS_ADDRESS


def line_settings_address(zone_id: int, base: int = LINE_SETTINGS_ADDRESS) -> int:
    return base + zone_id * LINE_RECORD_SIZE


def parse_line_setting(zone_id: int, record: bytes) -> LineSetting | None:
    """One 12-byte record; None if it does not look like one (other firmware)."""
    if len(record) < LINE_RECORD_SIZE:
        return None
    thresholds = tuple(b * 100 for b in record[:5])
    balance = record[LINE_BALANCE_OFFSET]
    if not all(0 < a < b for a, b in zip(thresholds, thresholds[1:])) or thresholds[0] == 0:
        return None
    if balance > max(BalanceType):
        return None
    detector = record[LINE_DETECTOR_OFFSET] & LINE_DETECTOR_MASK
    return LineSetting(zone_id, thresholds, balance, detector)  # type: ignore[arg-type]


def line_states(setting: LineSetting, ohm: int) -> tuple[LineState, LineState | None]:
    """(zone 1, zone 2) state for a reading; zone 2 is None on single zones."""
    t1, t2, t3, t4, t5 = setting.thresholds_ohm
    s, a = LineState.STANDBY, LineState.ALARM
    match setting.balance:
        case BalanceType.NORMALLY_CLOSED:
            # the panel reads an open contact and a cut line alike
            return (s if ohm < t2 else LineState.OPEN), None
        case BalanceType.NORMALLY_OPEN:
            # Prime/STUDIO: alarm (contact closed) up to the 4th threshold,
            # rest (contact open) above
            return (a if ohm < t4 else s), None
        case BalanceType.SINGLE if setting.pulse_detector:
            # Bilanciato + Tapparella / Inerziale (Prime/STUDIO): rest between
            # the 1st and 2nd threshold, tamper outside; the alarm is counted
            # from pulses, it has no band of its own
            if ohm < t1:
                return LineState.SHORT, None
            if ohm < t2:
                return s, None
            return LineState.TAMPER, None
        case BalanceType.SINGLE:
            # Prime/STUDIO "Bilanciato": short up to the 2nd threshold, rest
            # between the 2nd and the 3rd, open (contact or cut) above
            if ohm < t2:
                return LineState.SHORT, None
            if ohm < t3:
                return s, None
            return LineState.OPEN, None
        case BalanceType.DOUBLE:
            if ohm < t1:
                return LineState.SHORT, None
            if ohm < t2:
                return s, None
            if ohm < t3:
                return a, None
            return LineState.CUT, None
        case BalanceType.DOUBLE_ZONE:
            if ohm < t1:
                return s, s
            if ohm < t2:
                return a, s
            if ohm < t3:
                return s, a
            if ohm < t4:
                return a, a
            return LineState.TAMPER, LineState.TAMPER
        case BalanceType.DOUBLE_ZONE_EOL:
            if ohm < t1:
                return LineState.SHORT, LineState.SHORT
            if ohm < t2:
                return s, s
            if ohm < t3:
                return a, s
            if ohm < t4:
                return s, a
            if ohm < t5:
                return a, a
            return LineState.CUT, LineState.CUT
    return LineState.UNKNOWN, None


def is_double_zone(setting: LineSetting) -> bool:
    return setting.balance in (BalanceType.DOUBLE_ZONE, BalanceType.DOUBLE_ZONE_EOL)


@dataclass(frozen = True)
class TerminalLine:
    """A wired zone terminal with its last reading."""
    terminal_id: int
    setting: LineSetting
    zone_ids: tuple[int, ...]           # first zone, then the second of a double zone
    ohm: int | None = None

    @property
    def is_open(self) -> bool:
        return self.ohm is not None and self.ohm >= OPEN_LINE_OHM

    @property
    def states(self) -> tuple[LineState, LineState | None] | None:
        if self.ohm is None:
            return None
        return line_states(self.setting, self.ohm)
