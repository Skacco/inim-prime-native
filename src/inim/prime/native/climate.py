"""Thermostat programming and shutter positions: addresses, decoding, payloads.

Pure functions (no I/O), from Inim's own Prime SDK (the one inside the Inim
Home app) and matched on a 4.07 PR120 and a 5.00 PR060.

Thermostats
-----------
Every thermostat has a 195-byte programming record in panel memory, in one
table: the 30 keypad thermostats first, then the 15 probe thermostats, so the
record of thermostat ``index`` (1..45, as in the status table) is
``index - 1``. The table's address is entry 15 of the panel's address table
(0x1A002400 + 0x10 + 4 * entry): 0x18000 on a 4.07, 0xC43C on a 5.00.

    +0      mode: 0 off, 1 manual, 2 daily, 3 weekly, 4 antifreeze
    +1      season: 0 winter (heating), 1 summer (cooling)
    +2      manual set point
    +3      daily program: 24 set points, one per hour from 00:00
    +27     weekly program: 7 days x 24 set points, Monday first

A set point byte is ``tenths of a degree - 100``: 0 = 10.0 °C .. 255 = 35.5 °C.
The SDK changes the mode, the season, the manual set point or a program by
writing just those bytes.

Shutters
--------
A "Modulo tapparella Smart" moves to a position with the SDK's "activate
multiple outputs" command (65), as the Inim app does: the output is
``0x8000 | (module - 1)`` and the value one of the blind actions (5 open,
6 closed, 7 half, 8 one quarter, 9 three quarters).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Final

# --- thermostats -------------------------------------------------------------

ADDRESS_TABLE: Final[int] = 0x1A002400
ADDRESS_TABLE_LENGTH: Final[int] = 0x10 + 4 * 16
THERMOSTAT_TABLE_ENTRY: Final[int] = 15
THERMOSTAT_RECORD_SIZE: Final[int] = 195
THERMOSTAT_COUNT: Final[int] = 45

MODE_OFFSET: Final[int] = 0
SEASON_OFFSET: Final[int] = 1
MANUAL_OFFSET: Final[int] = 2
DAILY_OFFSET: Final[int] = 3
WEEKLY_OFFSET: Final[int] = 27
HOURS: Final[int] = 24
DAYS: Final[int] = 7

THERMOSTAT_MODES: Final[dict[int, str]] = {
    0: "off", 1: "manual", 2: "daily", 3: "weekly", 4: "antifreeze",
}
THERMOSTAT_SEASONS: Final[dict[int, str]] = {0: "winter", 1: "summer"}

MIN_TEMPERATURE: Final[float] = 10.0
MAX_TEMPERATURE: Final[float] = 35.5
TEMPERATURE_STEP: Final[float] = 0.1


@dataclass(frozen = True)
class ThermostatProgram:
    index: int
    mode: str                                   # THERMOSTAT_MODES value, or "unknown"
    season: str                                 # THERMOSTAT_SEASONS value, or "unknown"
    manual: float                               # °C
    daily: tuple[float, ...]                    # 24 set points, from 00:00
    weekly: tuple[tuple[float, ...], ...]       # 7 days (Monday first) x 24

    def set_point(self, weekday: int, hour: int) -> float:
        """The set point in force at that time (weekday 0 = Monday), in the
        current mode; the manual one when off or in antifreeze."""
        if self.mode == "daily":
            return self.daily[hour]
        if self.mode == "weekly":
            return self.weekly[weekday][hour]
        return self.manual


def thermostat_table_address(address_table: bytes) -> int | None:
    """Address of the programming table, from the panel's address table
    (read ADDRESS_TABLE_LENGTH bytes at ADDRESS_TABLE)."""
    offset = 0x10 + 4 * THERMOSTAT_TABLE_ENTRY
    if len(address_table) < offset + 4:
        return None
    address = int.from_bytes(address_table[offset:offset + 4], "little")
    return address if address not in (0, 0xFFFFFFFF) else None


def thermostat_record_address(table_address: int, index: int) -> int:
    """Address of thermostat ``index``'s record (1..45)."""
    if not 1 <= index <= THERMOSTAT_COUNT:
        raise ValueError(f"Invalid thermostat {index}")
    return table_address + (index - 1) * THERMOSTAT_RECORD_SIZE


def decode_temperature(raw: int) -> float:
    return round((raw + 100) / 10, 1)


def encode_temperature(celsius: float) -> int:
    """The set point byte for a temperature (10.0 .. 35.5 °C, 0.1 steps)."""
    tenths = round(float(celsius) * 10)
    if not MIN_TEMPERATURE * 10 <= tenths <= MAX_TEMPERATURE * 10:
        raise ValueError(f"Set point {celsius} out of range {MIN_TEMPERATURE}..{MAX_TEMPERATURE}")
    return tenths - 100


def parse_thermostat_program(index: int, raw: bytes) -> ThermostatProgram | None:
    """Decode one 195-byte record; None if it is not a programmed record
    (all 0xFF: memory never written)."""
    if len(raw) < THERMOSTAT_RECORD_SIZE or raw[:THERMOSTAT_RECORD_SIZE] == b"\xff" * THERMOSTAT_RECORD_SIZE:
        return None
    daily = tuple(decode_temperature(b) for b in raw[DAILY_OFFSET:DAILY_OFFSET + HOURS])
    week = raw[WEEKLY_OFFSET:WEEKLY_OFFSET + DAYS * HOURS]
    weekly = tuple(
        tuple(decode_temperature(b) for b in week[day * HOURS:(day + 1) * HOURS])
        for day in range(DAYS)
    )
    return ThermostatProgram(
        index = index,
        mode = THERMOSTAT_MODES.get(raw[MODE_OFFSET], "unknown"),
        season = THERMOSTAT_SEASONS.get(raw[SEASON_OFFSET], "unknown"),
        manual = decode_temperature(raw[MANUAL_OFFSET]),
        daily = daily,
        weekly = weekly,
    )


def parse_thermostat_programs(raw: bytes, indexes=None) -> dict[int, ThermostatProgram]:
    """{index: program} from the whole table (or its first records); only the
    ``indexes`` asked for, by default every record present."""
    wanted = range(1, THERMOSTAT_COUNT + 1) if indexes is None else indexes
    programs: dict[int, ThermostatProgram] = {}
    for index in wanted:
        start = (index - 1) * THERMOSTAT_RECORD_SIZE
        program = parse_thermostat_program(index, raw[start:start + THERMOSTAT_RECORD_SIZE])
        if program is not None:
            programs[index] = program
    return programs


def _key(table: dict[int, str], value: str, what: str) -> int:
    for key, name in table.items():
        if name == value:
            return key
    raise ValueError(f"Invalid {what} {value!r}: one of {', '.join(table.values())}")


def mode_write(mode: str) -> tuple[int, bytes]:
    """(record offset, bytes) to set the mode."""
    return MODE_OFFSET, bytes([_key(THERMOSTAT_MODES, mode, "mode")])


def season_write(season: str) -> tuple[int, bytes]:
    """(record offset, bytes) to set the season."""
    return SEASON_OFFSET, bytes([_key(THERMOSTAT_SEASONS, season, "season")])


def manual_write(celsius: float) -> tuple[int, bytes]:
    """(record offset, bytes) to set the manual set point."""
    return MANUAL_OFFSET, bytes([encode_temperature(celsius)])


def daily_write(set_points) -> tuple[int, bytes]:
    """(record offset, bytes) to set the daily program: 24 set points from 00:00."""
    points = list(set_points)
    if len(points) != HOURS:
        raise ValueError(f"The daily program has {HOURS} set points, got {len(points)}")
    return DAILY_OFFSET, bytes(encode_temperature(t) for t in points)


def weekly_write(day: int, set_points) -> tuple[int, bytes]:
    """(record offset, bytes) to set one day of the weekly program (0 = Monday)."""
    if not 0 <= day < DAYS:
        raise ValueError(f"Invalid day {day}")
    points = list(set_points)
    if len(points) != HOURS:
        raise ValueError(f"A day has {HOURS} set points, got {len(points)}")
    return WEEKLY_OFFSET + day * HOURS, bytes(encode_temperature(t) for t in points)


# --- shutters ----------------------------------------------------------------

ACTIVATE_MULTIPLE_OUTPUTS_OPERATION: Final[int] = 65
MULTIPLE_OUTPUTS_ENTRIES: Final[int] = 200
MULTIPLE_OUTPUTS_ANSWER_LENGTH: Final[int] = 1
BLIND_OUTPUT_FLAG: Final[int] = 0x8000
# position (%) -> blind action
BLIND_ACTIONS: Final[dict[int, int]] = {100: 5, 0: 6, 50: 7, 25: 8, 75: 9}
BLIND_POSITIONS: Final[tuple[int, ...]] = (0, 25, 50, 75, 100)


def nearest_blind_position(position: float) -> int:
    """The position a blind can go to (0/25/50/75/100) nearest to ``position``."""
    return min(BLIND_POSITIONS, key = lambda p: (abs(p - position), p))


def blind_output_id(module: int) -> int:
    """The output the command addresses for shutter module ``module`` (1..30)."""
    if not 1 <= module <= 30:
        raise ValueError(f"Invalid shutter module {module}")
    return BLIND_OUTPUT_FLAG | (module - 1)


def blind_command_data(moves) -> bytes:
    """The data of command 65 (after the user code) for ``moves``, a list of
    (module, position): 200 entries of (output u16 LE, action), the unused
    ones left at zero as the SDK does. Positions are 0/25/50/75/100."""
    moves = list(moves)
    if not moves or len(moves) > MULTIPLE_OUTPUTS_ENTRIES:
        raise ValueError("One to 200 shutters per command")
    data = bytearray(MULTIPLE_OUTPUTS_ENTRIES * 3)
    for n, (module, position) in enumerate(moves):
        if position not in BLIND_ACTIONS:
            raise ValueError(f"A blind goes to 0, 25, 50, 75 or 100, not {position}")
        data[n * 3:n * 3 + 3] = blind_output_id(module).to_bytes(2, "little") + bytes([BLIND_ACTIONS[position]])
    return bytes(data)
