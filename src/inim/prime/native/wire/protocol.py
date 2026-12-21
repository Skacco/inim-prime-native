from __future__ import annotations

import logging
import time
from typing import Final, Self

from inim.prime.native.const import CommandOperation, FrameOperation
from .cipher import Cipher
from .frame import OuterFrame, InnerFrame, Frame
from .payload import ReadRequestPayload, ReadResponsePayload, CommandWithPinRequestPayload, ChecksummedPayload, \
    CommandRequestPayload, CommandResponsePayload, CommandWithPinResponsePayload
from .transport import Transport


class ReplayMiss(LookupError):
    """A replayed request has no recorded answer."""


class Protocol:
    READ_REQUEST_MAX_CHUNK_SIZE: Final[int] = 1024
    # Prime/STUDIO writes configuration in blocks of up to 400 bytes
    WRITE_MAX_SIZE: Final[int] = 400

    __slots__ = (
        "_logger",
        "_crypto",
        "_transport",
        "_use_outer_frame",
        "_panel_pt",
        "_pt",
        "_time_offset",
        "_recording",
        "_replay",
    )

    # Prime/STUDIO's "PT" protocol (libdriver): once a panel answers with the
    # 0x5054 inner magic, requests carry that magic too and end with the time
    # (seconds since 2000-01-01, 4 bytes LE); the answers end with the panel's
    # time (4 bytes) and a status (2 bytes, 1 = time refused: resync, retry)
    PT_MAGIC: Final[bytes] = b"\x50\x54"
    PT_EPOCH: Final[int] = 946684800
    PT_TAIL: Final[int] = 6
    PT_TIME_REFUSED: Final[int] = 1

    def __init__(
            self,
            host: str,
            password: str,
            port: int,
            use_outer_frame: bool,
            logger: logging.Logger | None = None,
            connect_timeout: float = Transport.DEFAULT_CONNECT_TIMEOUT,
            receive_timeout: float = Transport.DEFAULT_RECEIVE_TIMEOUT,
    ) -> None:
        """
        Initialises the wire engine with connection parameters.
        No TCP connection is made here, call connect() to establish one.

        :param host:            IP address or hostname of the panel.
        :param password:        UTF-8 password string, 1–16 characters.
        :param port:            TCP port of the panel.
        :param logger:          Optional logger for debug and error messages.
        :param connect_timeout: Seconds before connect() gives up.
                                Defaults to Transport.DEFAULT_CONNECT_TIMEOUT.
        :param receive_timeout: Seconds before a pending reception raises TimeoutError.
                                Defaults to Transport.DEFAULT_RECEIVE_TIMEOUT.
        """

        self._logger = logger

        # AES-128-CBC cipher, owns the key and IV derived from the password.
        # The class never sees the raw password after this point.
        self._crypto = Cipher(password)

        self._use_outer_frame = use_outer_frame

        # PT protocol: the panel answered with it / requests use it
        self._panel_pt = False
        self._pt = False
        self._time_offset = 0
        self._recording: dict[str, str] | None = None
        self._replay: dict[str, str] | None = None

        # TCP transport, owns the connection lifecycle and raw byte exchange.
        self._transport = Transport(
            host = host,
            port = port,
            logger = logger,
            connect_timeout = connect_timeout,
            receive_timeout = receive_timeout,
        )

    #
    # Connection lifecycle
    #

    @property
    def is_connected(
            self,
    ) -> bool:
        """
        :return: True if the TCP connection to the panel is active and not closing.
        """
        return self._transport.is_connected

    async def connect(
            self,
    ) -> Self:
        """
        Opens the TCP connection to the panel.
        :raises TimeoutError:   If the connection times out.
        :raises OSError:        If the connection is refused or the host is unreachable.
        """
        await self._transport.connect()
        return self

    def disconnect(
            self,
    ) -> None:
        """
        Closes the TCP connection
        """
        self._transport.close()

    async def reconnect(
            self,
            delay: float = Transport.RECONNECT_DELAY,
    ) -> None:
        """
        Closes the current connection, waits briefly, then reconnects.
        :param delay:           Delay between reconnects.
                                Defaults to TransportConfig.RECONNECT_DELAY.
        :raises TimeoutError:   If the new connection attempt times out.
        :raises OSError:        If the connection is refused or the host is unreachable.
        """
        await self._transport.reconnect(delay)

    # ------------------------------------------------------------------
    # Raw read / command primitives
    # ------------------------------------------------------------------
    @property
    def uses_pt(self) -> bool:
        """True once the requests use Prime/STUDIO's PT protocol."""
        return self._pt

    ## Recording / replay of the answers (the start-up discovery read from a cache)
    @staticmethod
    def _cache_key(payload: bytes, operation: FrameOperation, length: int | None, masked: slice | None) -> str:
        """The request without the PIN (its bytes zeroed), as a cache key."""
        data = bytearray(payload)
        if masked is not None:
            for i in range(*masked.indices(len(data))):
                data[i] = 0
        return f"{operation.name}:{data.hex()}:{length}"

    def start_recording(self) -> None:
        """Keep every answer (PIN bytes zeroed) until stop_recording()."""
        self._recording = {}

    def stop_recording(self) -> dict[str, str]:
        recorded, self._recording = getattr(self, "_recording", None) or {}, None
        return recorded

    def start_replay(self, answers: dict[str, str]) -> None:
        """Answer from `answers` (a recording) without touching the panel;
        a request not in it raises ReplayMiss."""
        self._replay = answers

    def stop_replay(self) -> None:
        self._replay = None

    async def exchange_payload(
            self,
            payload: bytes,
            operation: FrameOperation,
            response_payload_length: int | None = None,
            masked: slice | None = None,
    ) -> bytes:
        replay = getattr(self, "_replay", None)
        if replay is not None:
            answer = replay.get(self._cache_key(payload, operation, response_payload_length, masked))
            if answer is None:
                raise ReplayMiss(f"{operation.name} request not in the recording")
            data = bytearray.fromhex(answer)
            if masked is not None:   # the PIN echoed back: from this request
                for i in range(*masked.indices(min(len(data), len(payload)))):
                    data[i] = payload[i]
            return bytes(data)
        response = await self._exchange_live(payload, operation, response_payload_length, masked)
        recording = getattr(self, "_recording", None)
        if recording is not None:
            data = bytearray(response)
            if masked is not None:
                for i in range(*masked.indices(len(data))):
                    data[i] = 0
            recording[self._cache_key(payload, operation, response_payload_length, masked)] = data.hex()
        return response

    async def _exchange_live(
            self,
            payload: bytes,
            operation: FrameOperation,
            response_payload_length: int | None,
            masked: slice | None,
    ) -> bytes:
        # as Prime/STUDIO: the first request goes the old way; once the panel
        # answers with PT, every request uses PT
        if self._panel_pt and not self._pt:
            self._pt = True
            if self._logger:
                self._logger.debug("PROTOCOL -> panel answers PT: requests use the PT protocol")
        return await self._exchange_pt(payload, operation, response_payload_length, masked)

    async def _exchange_pt(
            self,
            payload: bytes,
            operation: FrameOperation,
            response_payload_length: int | None,
            masked: slice | None,
    ) -> bytes:
        if not self._pt:
            return await self._exchange_once(payload, operation, response_payload_length, masked, False)
        for attempt in range(2):
            sent = int(time.time()) - self.PT_EPOCH
            stamped = payload + ((sent + self._time_offset) & 0xFFFFFFFF).to_bytes(4, "little")
            length = response_payload_length + self.PT_TAIL if response_payload_length is not None else None
            response = await self._exchange_once(stamped, operation, length, masked, True)
            if len(response) < self.PT_TAIL:
                return response
            tail = response[-self.PT_TAIL:]
            status = int.from_bytes(tail[4:6], "little")
            if status == self.PT_TIME_REFUSED and attempt == 0:
                self._time_offset = int.from_bytes(tail[0:4], "little") - sent
                if self._logger:
                    self._logger.debug("PROTOCOL -> PT time refused, offset now %d s", self._time_offset)
                continue
            return response[:-self.PT_TAIL]
        return response[:-self.PT_TAIL]

    async def _exchange_once(
            self,
            payload: bytes,
            operation: FrameOperation,
            response_payload_length: int | None,
            masked: slice | None,
            pt: bool,
    ) -> bytes:
        if self._logger and self._logger.isEnabledFor(logging.DEBUG):
            self._logger.debug(
                "PROTOCOL -> TX %s payload (plain) %s, expected response payload %s bytes",
                operation.name, self._hex(payload, masked), response_payload_length,
            )

        # Encrypt the payload using AES-128-CBC
        encrypted_payload = self._crypto.encrypt(
            plaintext = payload,
        )

        inner_frame = InnerFrame.build(
            encrypted_payload = encrypted_payload,
            operation = operation,
        )
        if pt:
            inner_frame.header.magic = self.PT_MAGIC

        frame: Frame = inner_frame

        if self._use_outer_frame:
            frame = OuterFrame.build(
                inner_frame = inner_frame,
                response_payload_length = response_payload_length,
            )

        # Send the frame and receive the raw response
        response_frame = await self._transport.exchange_frame(
            frame.to_bytes(),
            frame.header_type,
        )

        response_encrypted_payload: bytes
        # Strip headers and validate, returns the encrypted response payload
        if self._use_outer_frame:
            response_encrypted_payload = OuterFrame.disassemble(response_frame)
        else:
            response_encrypted_payload = InnerFrame.disassemble(response_frame)

        inner_start = 12 if self._use_outer_frame else 0
        if response_frame[inner_start:inner_start + 2] == self.PT_MAGIC:
            self._panel_pt = True

        # Decrypt and return the plaintext response
        response_payload = self._crypto.decrypt(response_encrypted_payload)

        if self._logger and self._logger.isEnabledFor(logging.DEBUG):
            self._logger.debug(
                "PROTOCOL -> RX header %s, payload (plain, %d bytes) %s",
                response_frame[:22].hex(" "), len(response_payload),
                self._hex(response_payload[:64], masked),
            )

        return response_payload


    @staticmethod
    def _hex(data: bytes, masked: slice | None = None) -> str:
        """Hex dump for the debug log; the bytes in `masked` (the PIN) are written as '**'."""
        out = [f"{b:02x}" for b in data]
        if masked is not None:
            for i in range(*masked.indices(len(out))):
                out[i] = "**"
        return " ".join(out)

    async def execute_command(
            self,
            operation: CommandOperation,
            data: bytes | None = None,
            response_payload_data_length: int | None = None,
    ) -> bytes:

        # the whole response payload: its header in front of the data (a PrimeLAN board sends only this many bytes)
        response_payload_length = response_payload_data_length + CommandResponsePayload.Layout.data.start if response_payload_data_length is not None else None

        payload = CommandRequestPayload.assemble(
            operation = operation,
            data = data,
        )

        response_payload = await self.exchange_payload(
            payload = payload,
            operation = FrameOperation.COMMAND,
            response_payload_length = response_payload_length,
        )

        return CommandResponsePayload.disassemble(response_payload)

    async def execute_command_with_pin(
            self,
            operation: CommandOperation,
            data: bytes | None = None,
            pin: str | None = None,
            response_payload_data_length: int | None = None,
    ) -> bytes:

        response_payload_length = response_payload_data_length + CommandWithPinResponsePayload.Layout.data.start if response_payload_data_length is not None else None

        payload = CommandWithPinRequestPayload.assemble(
            operation = operation,
            pin = pin,
            data = data,
        )

        response_payload = await self.exchange_payload(
            payload = payload,
            operation = FrameOperation.COMMAND,
            response_payload_length = response_payload_length,
            masked = CommandWithPinRequestPayload.Layout.pin,
        )

        return CommandWithPinResponsePayload.disassemble(response_payload)

    async def read_memory(
            self,
            start_address: int,
            bytes_to_read: int
    ) -> bytes:
        """
        Reads the specified amount of bytes from the memory starting at the specified address.
        :param start_address:   Memory address to start reading from.
        :param bytes_to_read:   Number of bytes to read.
        :return:                The bytes read from the memory, merged into one buffer without checksum.
        """

        result = bytearray(bytes_to_read)

        num_chunks = (bytes_to_read + self.READ_REQUEST_MAX_CHUNK_SIZE - 1) // self.READ_REQUEST_MAX_CHUNK_SIZE

        for chunk_index in range(num_chunks):
            offset = chunk_index * self.READ_REQUEST_MAX_CHUNK_SIZE

            # Last chunk may be smaller than the maximum read request chunk size
            chunk_size = min(self.READ_REQUEST_MAX_CHUNK_SIZE, bytes_to_read - offset)

            address = start_address + offset

            response_payload_chunk = await self._read_memory_chunk(
                address = address,
                chunk_length = chunk_size,
                transfer_length = bytes_to_read if chunk_index == 0 else None
            )

            result[offset: offset + chunk_size] = response_payload_chunk

        return bytes(result)

    async def _read_memory_chunk(
            self,
            address: int,
            chunk_length: int,
            transfer_length: int | None = None,
    ) -> bytes:
        """
        Reads a memory chunk of the specified amount of bytes, starting at the specified address.
        :param address:         Memory address to start reading from.
        :param chunk_length:    Number of bytes to read in the current chunk. This value is <= than the maximum read request chunk size.
        :param transfer_length: Total number of bytes to read in the read memory operation. This value is None if this is not the first chunk in the operation.
        :return:                The bytes read from the memory, without checksum.
        """

        # Build the plaintext read request payload
        payload = ReadRequestPayload.assemble(
            address = address,
            chunk_length = chunk_length,
            transfer_length = transfer_length,
        )

        response_payload_bytes = await self.exchange_payload(
            payload = payload,
            operation = FrameOperation.READ,
            response_payload_length = chunk_length + ChecksummedPayload.Layout.checksum_size,
        )

        # Validate the response payload, strip checksum, and returns read bytes
        return ReadResponsePayload.disassemble(response_payload_bytes)

    async def write_memory(
            self,
            start_address: int,
            data: bytes,
    ) -> None:
        """
        Writes bytes to the memory, as Prime/STUDIO does (a read-type frame
        with the write flag, without its programming session).
        :param start_address:   Memory address to start writing at.
        :param data:            The bytes to write (at most WRITE_MAX_SIZE).
        :raises ConnectionError: if the panel does not confirm the write.
        """
        if not data or len(data) > self.WRITE_MAX_SIZE:
            raise ValueError(f"Write 1..{self.WRITE_MAX_SIZE} bytes, not {len(data)}")
        header = (
            start_address.to_bytes(8, "little")
            + len(data).to_bytes(4, "little")
            + len(data).to_bytes(4, "little")
            + b"\x01\x00\x11"
        )
        request = header + bytes([sum(header) & 0xFF]) + bytes(data)
        # the panel answers with the 8-bit sum of the data
        ack = await self.exchange_payload(
            payload = request,
            operation = FrameOperation.READ,
            response_payload_length = 1,
        )
        if not ack or ack[0] != sum(data) & 0xFF:
            raise ConnectionError(f"Panel did not confirm the write at {start_address:#x}")

    
    # ------------------------------------------------------------------
    # Context manager
    # ------------------------------------------------------------------

    async def __aenter__(self) -> "Protocol":
        await self.connect()
        return self

    async def __aexit__(self, *_: object) -> None:
        self.disconnect()
