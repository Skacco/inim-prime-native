from inim.prime.native import peripherals as per


def _rec(text: bytes, action: int, param: int) -> bytes:
    tail = bytes.fromhex("ffff000000ffffffff000000000000010000 00".replace(" ", ""))
    return text.ljust(16, b"\0") + bytes([action]) + param.to_bytes(2, "little") + tail


def test_sms_commands():
    empty = b"\0" * 16 + b"\xff" * 12 + bytes.fromhex("00000000000001000000")
    raw = (_rec(b"SPENTO", 1, 0) + _rec(b"CANCELLO", 5, 8) + _rec(b"STOPTEL", 3, 0)
           + _rec(b"STOPALARM", 2, 0) + empty * 20)
    assert len(raw) == 24 * 38
    assert per.parse_sms_commands(raw) == [
        {"index": 1, "text": "SPENTO", "action": "scenario", "target": 0},
        {"index": 2, "text": "CANCELLO", "action": "output", "target": 7},
        {"index": 3, "text": "STOPTEL", "action": "clear_calls"},
        {"index": 4, "text": "STOPALARM", "action": "stop_alarms"},
    ]
    assert per.sms_commands_address(1) == 0x60180008000


def test_domotic_config():
    shutter = bytes.fromhex("6842000074400000dc050000fa00000004000300")
    assert per.parse_domotic_config(shutter) == {
        "function": "shutter", "mode": "smart_shutter",
        "up_time": 17000, "down_time": 16500, "extra_time": 1500,
    }
    light = bytes.fromhex("e02e0000e02e0000b80b0000fa00000004000102")
    assert per.parse_domotic_config(light) == {"function": "light", "mode": "light_2_buttons_2_relays"}
    unused = bytes.fromhex("e02e0000e02e0000b80b0000fa00000004000000")
    assert per.parse_domotic_config(unused) == {"function": "generic"}
