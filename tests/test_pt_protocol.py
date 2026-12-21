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

    async def _exchange_once(self, payload, operation, response_payload_length, masked, pt):
        self.sent.append((payload, pt, response_payload_length))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_pt_from_the_request_after_a_pt_answer():
    p = _Fake([b"ok" + bytes(6)])
    out = asyncio.run(p.exchange_payload(b"\x07\x00\x00\x00", FrameOperation.COMMAND, 8))
    assert out == b"ok" and p.uses_pt
    assert p.sent[0][1] is True and len(p.sent[0][0]) == 8


def test_pt_time_refused_resyncs_and_retries():
    panel_time = 900_000_000
    p = _Fake([b"x" + panel_time.to_bytes(4, "little") + b"\x01\x00", b"ok" + bytes(6)])
    p._pt = True
    out = asyncio.run(p.exchange_payload(b"\x17\x00\x00\x00", FrameOperation.COMMAND))
    assert out == b"ok"
    stamp = int.from_bytes(p.sent[1][0][-4:], "little")
    assert abs(stamp - panel_time) <= 2


def test_closed_connection_is_not_retried():
    p = _Fake([ConnectionError("closed")])
    p._panel_pt = False
    try:
        asyncio.run(p.exchange_payload(b"\x07\x00\x00\x00", FrameOperation.COMMAND))
    except ConnectionError:
        pass
    else:
        raise AssertionError("expected ConnectionError")
    assert not p.uses_pt


def test_response_length_counts_the_full_padding_block():
    from inim.prime.native.wire.cipher import Cipher
    from inim.prime.native.wire.frame import InnerFrame, OuterFrame
    inner = InnerFrame.build(encrypted_payload=bytes(16), operation=FrameOperation.COMMAND)
    for plain in (38, 218, 224, 1031):
        outer = OuterFrame.build(inner_frame=inner, response_payload_length=plain)
        encrypted = len(Cipher("pass").encrypt(bytes(plain)))
        assert outer.header.response_inner_frame_length_int == encrypted + 10, plain


def test_empty_answer_says_so():
    from inim.prime.native.wire.header import OuterHeader
    from inim.prime.native.wire.transport import Transport

    async def run():
        t = Transport("x", 1)
        t._reader = asyncio.StreamReader()
        t._reader.feed_data(b"PS" + bytes(10))   # outer header declaring 0 bytes
        try:
            await t._receive(OuterHeader)
        except ValueError as err:
            return str(err)
    assert "Empty response" in asyncio.run(run())
