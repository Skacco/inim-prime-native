"""Timers: addresses and decoding of the programmed times (Prime/STUDIO's
"Timer" page). Pure functions (no I/O).
"""
from __future__ import annotations

import re

# Timers (read like Prime/STUDIO's monitoring page does): 40 timers, one bit
# each in two 6-byte masks, labels in a 16-byte label table.
TIMERS_COUNT = 40
# 0x1403DEC0 = 335797248. The previous value pointed 512 bytes earlier, into
# the arming-scenario label table, so timers were read as "SCENARIO 019..050".
TIMER_LABELS_ADDRESS = 335797248
TIMER_LABEL_SIZE = 16
TIMERS_ACTIVE_ADDRESS = 0x10089C40
TIMERS_ENABLED_ADDRESS = 0x000057DC
TIMERS_MASK_SIZE = 6
# by firmware major: the enable mask moves on firmware 5 (read on a Prime060
# 5.00, as Prime/STUDIO's "eep_user_timer_enable")
TIMERS_ENABLED_ADDRESS_BY_MAJOR = {
    "1": 0x00005AD4, "2": 0x00005AD4, "3": TIMERS_ENABLED_ADDRESS, "4": TIMERS_ENABLED_ADDRESS, "5": 0x000063AC,
}
# 1.x to 3.x from Prime/STUDIO's Centrale5.dll: only read, not written
TIMERS_READ_ONLY_MAJORS = frozenset({"1", "2", "3"})
TIMERS_ACTIVE_ADDRESS_BY_MAJOR = {"1": 0x10089F34, "2": 0x10089F34}   # the others: TIMERS_ACTIVE_ADDRESS
# The labels move with the firmware too: their address is in the panel's label
# pointer table (extras.LABEL_POINTERS["timer"]); TIMER_LABELS_ADDRESS is 4.07's
# Timer programming, as Prime/STUDIO reads it (firmware 4.07): 180 bytes per
# timer (firmware 5: same layout at its own address). 7 days of 8 bytes, Sunday first: hours on1, on2, off1, off2, then the
# minutes in the same order; 0xFF = no slot. Then 15 exceptions of 8 bytes:
# month from (0 = January), day from, month to, day to, hour on, minute on,
# hour off, minute off. The last 4 bytes are left alone.
TIMER_PROGRAM_ADDRESS = {"4": 0x14086544, "5": 0x140A0570}
# 1.x to 3.x: read only (from Prime/STUDIO's Centrale5.dll, not tried on a
# panel; no astronomical timers read there)
TIMER_PROGRAM_READ_ADDRESS = {**TIMER_PROGRAM_ADDRESS, "1": 0x1406C650, "2": 0x1406C650, "3": 0x14086544}
TIMER_PROGRAM_SIZE = 180
TIMER_EXCEPTIONS_OFFSET = 56
TIMER_EXCEPTIONS = 15
# Astronomical offsets: 8 bytes per timer, seconds after sunset and after
# sunrise (int32 LE); 100000 or -1 = not an astronomical timer.
TIMER_ASTRO_ADDRESS = {"4": 0x14100894, "5": 0x1413BF18}
TIMER_ASTRO_UNSET = (100000, -1)


def parse_hhmm(value: str) -> tuple[int, int]:
    """"HH:MM" -> (hours, minutes), checked."""
    match = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", value or "")
    if not match or int(match[1]) > 23 or int(match[2]) > 59:
        raise ValueError(f"Invalid time {value!r} (HH:MM)")
    return int(match[1]), int(match[2])


def day_offset(day: int) -> int:
    """Offset of a day (0 = Monday) in a timer record, where Sunday comes first."""
    return 8 * ((day + 1) % 7)


def parse_exceptions(record: bytes) -> tuple | None:
    """((from "dd/mm", to "dd/mm", on "HH:MM", off "HH:MM"), ...) or None if not plausible."""
    result = []
    for n in range(TIMER_EXCEPTIONS):
        e = record[TIMER_EXCEPTIONS_OFFSET + 8 * n:TIMER_EXCEPTIONS_OFFSET + 8 * n + 8]
        if len(e) < 8 or e[0] == 0xFF:
            continue
        mf, df, mt, dt, hon, mon, hoff, moff = e
        if mf > 11 or mt > 11 or not 1 <= df <= 31 or not 1 <= dt <= 31:
            return None
        on = f"{hon:02d}:{mon:02d}" if hon <= 23 and mon <= 59 else ""
        off = f"{hoff:02d}:{moff:02d}" if hoff <= 23 and moff <= 59 else ""
        result.append((f"{df:02d}/{mf + 1:02d}", f"{dt:02d}/{mt + 1:02d}", on, off))
    return tuple(result)


def build_exceptions(items: list[tuple[str, str, str, str]]) -> bytes:
    """15 exception records from (from "dd/mm", to "dd/mm", on, off); empty slots 0xFF."""
    if len(items) > TIMER_EXCEPTIONS:
        raise ValueError(f"At most {TIMER_EXCEPTIONS} exceptions")
    out = bytearray(b"\xff" * (8 * TIMER_EXCEPTIONS))
    for n, (start, end, on, off) in enumerate(items):
        (df, mf), (dt, mt) = parse_ddmm(start), parse_ddmm(end)
        hon, mon = parse_hhmm(on) if on else (0xFF, 0xFF)
        hoff, moff = parse_hhmm(off) if off else (0xFF, 0xFF)
        out[8 * n:8 * n + 8] = bytes([mf - 1, df, mt - 1, dt, hon, mon, hoff, moff])
    return bytes(out)


def parse_ddmm(value: str) -> tuple[int, int]:
    """"dd/mm" -> (day, month), checked."""
    match = re.fullmatch(r"\s*(\d{1,2})/(\d{1,2})\s*", value or "")
    if not match or not 1 <= int(match[1]) <= 31 or not 1 <= int(match[2]) <= 12:
        raise ValueError(f"Invalid date {value!r} (dd/mm)")
    return int(match[1]), int(match[2])


def parse_timer_program(raw: bytes, astro_raw: bytes) -> dict[int, tuple]:
    """{timer: (days, astro, exceptions)} from the timer table; {} if it does not look like one."""
    result: dict[int, tuple] = {}
    for i in range(min(len(raw) // TIMER_PROGRAM_SIZE, len(astro_raw) // 8)):
        record = raw[i * TIMER_PROGRAM_SIZE:(i + 1) * TIMER_PROGRAM_SIZE]
        days = []
        for day in range(7):
            entry = record[day_offset(day):day_offset(day) + 8]
            hours, minutes = entry[:4], entry[4:]
            slots = []
            for on, off in ((0, 2), (1, 3)):
                if hours[on] == 0xFF or hours[off] == 0xFF:
                    continue
                if hours[on] > 23 or hours[off] > 23 or minutes[on] > 59 or minutes[off] > 59:
                    return {}   # not a timer table on this panel
                slots.append((f"{hours[on]:02d}:{minutes[on]:02d}", f"{hours[off]:02d}:{minutes[off]:02d}"))
            days.append(tuple(slots))
        sunset = int.from_bytes(astro_raw[i * 8:i * 8 + 4], "little", signed = True)
        sunrise = int.from_bytes(astro_raw[i * 8 + 4:i * 8 + 8], "little", signed = True)
        astro = None
        if sunset not in TIMER_ASTRO_UNSET and sunrise not in TIMER_ASTRO_UNSET:
            if abs(sunset) > 86400 or abs(sunrise) > 86400:
                return {}
            astro = (sunset // 60, sunrise // 60)
        exceptions = parse_exceptions(record)
        if exceptions is None:
            return {}
        result[i] = (tuple(days), astro, exceptions)
    return result
