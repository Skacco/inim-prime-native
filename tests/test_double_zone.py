from inim.prime.native.models.terminals import TerminalStatus, TerminalType
from inim.prime.native.models.zones import DoubleZone, ZoneSetting


def _status(mem0: bool, byp0: bool, mem1: bool, byp1: bool) -> TerminalStatus:
    raw = bytearray(10)
    raw[2] = (0x01 if mem0 else 0) | (0x10 if byp0 else 0)
    raw[6] = (0x01 if mem1 else 0) | (0x10 if byp1 else 0)
    return TerminalStatus(raw=bytes(raw), type=TerminalType.UNKNOWN)


def _zone(status: TerminalStatus) -> DoubleZone:
    setting = ZoneSetting(raw=b"", partitions=frozenset({1}))
    return DoubleZone.decode(15, status, 15, "A", setting, 1020, "B", setting)


def test_alarm_memory_after_update_follows_the_memory_bit_not_the_bypass_bit():
    zone = _zone(_status(False, False, False, False))
    # memory on the second zone, bypass on the first
    zone.update_status(_status(False, True, True, False))
    assert zone.zone_0.zone_status.alarm_memory is False
    assert zone.zone_0.zone_status.bypass is True
    assert zone.zone_1.zone_status.alarm_memory is True
    assert zone.zone_1.zone_status.bypass is False


def test_alarm_memory_on_first_read():
    zone = _zone(_status(True, False, False, True))
    assert zone.zone_0.zone_status.alarm_memory is True
    assert zone.zone_1.zone_status.alarm_memory is False
