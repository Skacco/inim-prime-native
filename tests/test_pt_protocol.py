import asyncio

from inim.prime.native.const import FrameOperation
from inim.prime.native.wire.protocol import Protocol


class _Fake(Protocol):
    """Protocol with the wire replaced: answers from a script."""

    def __init__(self, answers):
        self._logger = None
        self._use_outer_frame = True
        self._panel_pt = True
        self._pt = False
        self._time_offset = 0
        self.sent = []
        self.answers = list(answers)
        self.reconnects = 0

        class _T:
            async def reconnect(t, delay=0):
                self.reconnects += 1
        self._transport = _T()

    async def _exchange_once(self, payload, operation, response_payload_length, masked, pt):
        self.sent.append((payload, pt, response_payload_length))
        if not self.sent[1:] and not self._panel_pt and len(self.answers) > 1:
            self._panel_pt = True   # first answer: PT
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_pt_from_the_request_after_a_pt_answer():
    p = _Fake([b"ok" + bytes(6)])
    out = asyncio.run(p.exchange_payload(b"\x07\x00\x00\x00", FrameOperation.COMMAND, 8))
    assert out == b"ok" and p.uses_pt and p.reconnects == 0
    assert p.sent[0][1] is True and len(p.sent[0][0]) == 8


def test_command_closed_switches_to_pt_and_strips_tail():
    p = _Fake([ConnectionError("closed"), b"\x07\x00\x00\x00data" + bytes(6)])
    p._panel_pt = False
    out = asyncio.run(p.exchange_payload(b"\x07\x00\x00\x00", FrameOperation.COMMAND, 8))
    assert out == b"\x07\x00\x00\x00data"
    assert p.uses_pt and p.reconnects == 1
    first, second = p.sent
    assert first == (b"\x07\x00\x00\x00", False, 8)
    assert second[1] is True and len(second[0]) == 8 and second[2] == 14


def test_pt_time_refused_resyncs_and_retries():
    panel_time = 900_000_000
    p = _Fake([b"x" + panel_time.to_bytes(4, "little") + b"\x01\x00", b"ok" + bytes(6)])
    p._pt = True
    out = asyncio.run(p.exchange_payload(b"\x17\x00\x00\x00", FrameOperation.COMMAND))
    assert out == b"ok"
    stamp = int.from_bytes(p.sent[1][0][-4:], "little")
    assert abs(stamp - panel_time) <= 2


def test_read_errors_are_not_retried():
    p = _Fake([ConnectionError("closed")])
    p._panel_pt = False
    try:
        asyncio.run(p.exchange_payload(b"r", FrameOperation.READ))
    except ConnectionError:
        pass
    else:
        raise AssertionError("expected ConnectionError")
    assert not p.uses_pt
