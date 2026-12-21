import asyncio

import pytest

from inim.prime.native.const import FrameOperation
from inim.prime.native.wire.protocol import Protocol, ReplayMiss


class _Panel(Protocol):
    """Protocol answering from a function instead of the wire."""

    def __init__(self, answer):
        self._logger = None
        self._recording = None
        self._replay = None
        self.answer = answer
        self.asked = 0

    async def _exchange_live(self, payload, operation, length, masked):
        self.asked += 1
        return self.answer(payload)


PIN = slice(4, 10)


def test_record_then_replay_without_the_panel_and_without_the_pin():
    p = _Panel(lambda payload: payload[:10] + b"\x01\x02")   # echoes the PIN like the panel
    request = b"\x07\x00\x00\x00" + b"123456" + b"\x00\x00"
    p.start_recording()
    live = asyncio.run(p.exchange_payload(request, FrameOperation.COMMAND, 12, PIN))
    recorded = p.stop_recording()
    assert "313233343536" not in "".join(recorded) + "".join(recorded.values())
    p.start_replay(recorded)
    again = asyncio.run(p.exchange_payload(request, FrameOperation.COMMAND, 12, PIN))
    assert again == live and p.asked == 1
    with pytest.raises(ReplayMiss):
        asyncio.run(p.exchange_payload(b"\x08", FrameOperation.COMMAND, 1))


def test_bad_cache_is_not_used():
    from inim.prime.native.client import Client
    c = Client.__new__(Client)
    assert asyncio.run(c.initialize_cached(None)) is False
    assert asyncio.run(c.initialize_cached({"version": 0, "answers": {"x": "00"}})) is False
