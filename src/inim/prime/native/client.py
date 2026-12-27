from __future__ import annotations

import asyncio
import logging
from types import MappingProxyType
from typing import Self

from inim.prime.native import climate, icons as icon_table
from inim.prime.native.const import CommandOperation, Panel
from inim.prime.native.helpers.partitions import (
    get_zone_ids_by_partition,
    initialize_partitions,
    update_partition_statuses,
)
from inim.prime.native.helpers.terminals import (
    initialize_terminals,
    update_terminal_statuses,
)
from inim.prime.native.models.outputs import Output
from inim.prime.native.models.partitions import ArmingStatus, Partition
from inim.prime.native.models.terminals import Terminal
from inim.prime.native.models.zones import Zone, ZoneTerminal, DoubleZone, SingleZone
from inim.prime.native.operations.outputs.set_output_status import set_output_status
from inim.prime.native.operations.panel.get_panel_info import get_panel_info
from inim.prime.native.operations.partitions.reset_partition_alarm_memories import reset_partition_memories
from inim.prime.native.operations.partitions.set_partition_arming_statuses import set_partition_arming_statuses
from inim.prime.native.operations.zones.const import (
    ZONE_1_ID_OFFSET, get_zone_1_id_offset,
)
from inim.prime.native.operations.zones.set_zone_bypass import set_zone_bypass
from inim.prime.native.operations.terminals.get_terminal_resistances import (
    get_line_settings,
    get_terminal_resistances,
)
from inim.prime.native.operations.thermostats.get_thermostats import (
    get_thermostat_labels,
    get_thermostat_temperatures,
)
from inim.prime.native.models.line_resistances import (
    LineSetting,
    line_settings_base,
    panel_resistances_address,
)
from inim.prime.native.models.thermostats import Thermostat, thermostat_name
from inim.prime.native.models.radio import RadioDevice, RadioStatus, radio_devices_address
from inim.prime.native.operations.radio.get_radio import get_radio_devices, get_radio_status
from inim.prime.native.utils import Interval, make_intervals
from inim.prime.native.wire.protocol import Protocol, ReplayMiss
from inim.prime.native.wire.transport import Transport


# the layout of init_cache: a different one is not used
INIT_CACHE_VERSION = 1


class NotInitializedError(RuntimeError):
    """Raised when a client operation requires initialise() to have been called first."""


class Client:
    """
    High-level, stateful client for an INIM Prime alarm panel.

    Wraps the low-level :class:`Protocol` wire engine together with the
    initialisation / update helpers and the individual command operations
    of the ``inim.prime.native`` package, exposing a single object that:

    * owns the TCP connection lifecycle,
    * discovers terminals (zones, double-zones, outputs) and partitions,
    * refreshes their status on demand,
    * sends arm/disarm, zone bypass, output and alarm-memory-reset commands.

    Instances are meant to back something like a Home Assistant integration:
    create one ``Client`` per panel, ``connect()`` + ``initialise()`` it once
    (e.g. in a config entry setup), then let a polling coordinator call
    ``update_status()`` and the various command methods.

    Not thread-safe across event loops, but safe to call concurrently from
    coroutines on the same loop: every method that talks to the panel is
    serialised through an internal ``asyncio.Lock`` since the wire protocol
    is a single stateful TCP connection.
    """
    ###
    ### Attributes
    ###
    __slots__ = (
        "_protocol",
        "_pin",
        "_logger",
        "_lock",
        "_terminals",
        "_terminal_intervals",
        "_zone_to_terminal",
        "_zone_1_id_offset",
        "_zones",
        "_outputs",
        "_output_intervals",
        "_single_zones",
        "_single_zone_intervals",
        "_double_zones",
        "_double_zone_intervals",
        "_zone_terminals",
        "_zone_terminal_intervals",
        "_partitions",
        "_serial_number",
        "_firmware",
        "_model",
        "_initialized",
        "_thermostat_table_address",
        "_icon_table_address",
        "_init_cache",
    )

    ###
    ### Constructors
    ###
    def __init__(
            self,
            host: str,
            password: str,
            use_outer_frame: bool,
            port: int = Panel.DEFAULT_PORT,
            pin: str | None = None,
            logger: logging.Logger | None = None,
            connect_timeout: float = Transport.DEFAULT_CONNECT_TIMEOUT,
            receive_timeout: float = Transport.DEFAULT_RECEIVE_TIMEOUT,
    ) -> None:
        """
        Creates the client. No TCP connection is made here, call connect()
        (or use the client as an async context manager) to establish one.

        :param host:            IP address or hostname of the panel.
        :param password:        UTF-8 password string, 1-16 characters, used to derive
                                the AES-128-CBC key/IV for the wire protocol.
        :param use_outer_frame: Whether the panel expects frames wrapped in an outer frame.
                                Set True if using PrimeLAN card, False otherwise
        :param port:            TCP port of the panel. Defaults to Panel.DEFAULT_PORT.
        :param pin:             Default user PIN used for commands that require one
                                (arming, bypass, output control, alarm reset, status reads
                                on some panels) when no per-call PIN is supplied.
        :param logger:          Optional logger for debug and error messages.
        :param connect_timeout: Seconds before connect() gives up.
        :param receive_timeout: Seconds before a pending reception raises TimeoutError.
        """
        self._protocol = Protocol(
            host = host,
            password = password,
            port = port,
            use_outer_frame = use_outer_frame,
            logger = logger,
            connect_timeout = connect_timeout,
            receive_timeout = receive_timeout,
        )

        self._pin = pin
        self._logger = logger
        self._lock = asyncio.Lock()
        self._thermostat_table_address: int | None = None
        self._icon_table_address: int | None = None

        self._terminals: dict[int, Terminal] = {}
        self._terminal_intervals: list[Interval] = []
        self._zone_to_terminal: dict[int, int] = {}
        self._zone_1_id_offset: int = ZONE_1_ID_OFFSET
        self._zones: dict[int, Zone] = {}
        self._outputs: dict[int, Output] = {}
        self._output_intervals: list[Interval] = []
        self._single_zones: dict[int, SingleZone] = {}
        self._single_zone_intervals: list[Interval] = []
        self._double_zones: dict[int, DoubleZone] = {}
        self._double_zone_intervals: list[Interval] = []
        self._zone_terminals: dict[int, ZoneTerminal] = {}
        self._zone_terminal_intervals: list[Interval] = []
        self._partitions: dict[int, Partition] = {}

        self._serial_number: str | None = None
        self._firmware: str | None = None
        self._model: str | None = None

        self._initialized = False
        self._init_cache: dict | None = None

    ###
    ### Connection lifecycle
    ###
    @property
    def is_connected(self) -> bool:
        """:return: True if the TCP connection to the panel is active and not closing."""
        return self._protocol.is_connected

    @property
    def is_initialized(self) -> bool:
        """:return: True once initialise() has completed successfully at least once."""
        return self._initialized

    async def connect(self) -> Self:
        """Opens the TCP connection to the panel."""
        await self._protocol.connect()
        return self

    def disconnect(self) -> None:
        """Closes the TCP connection."""
        self._protocol.disconnect()

    async def reconnect(self, delay: float = Transport.RECONNECT_DELAY) -> None:
        """Closes the current connection, waits briefly, then reconnects."""
        await self._protocol.reconnect(delay)

    async def __aenter__(self) -> Self:
        await self.connect()
        return self

    async def __aexit__(self, *_: object) -> None:
        self.disconnect()

    ###
    ### Initialization
    ###
    async def initialize(self) -> None:
        """
        Performs full panel discovery: reads panel info, terminals (zones,
        double-zones, outputs) and partitions, and stores them on the client.

        Must be called (and awaited) once, after connect(), before using any
        of the status/command accessors below.

        The answers are recorded: init_cache then holds them, for
        initialize_cached() at the next start.
        """

        async with self._lock:
            self._protocol.start_recording()
            try:
                found = await self._discover()
            finally:
                recorded = self._protocol.stop_recording()
            self._apply(found)
            self._init_cache = {"version": INIT_CACHE_VERSION, "answers": recorded}

    async def initialize_cached(self, cache: dict | None) -> bool:
        """
        The discovery from a cache (init_cache of an earlier start), without
        asking the panel: the names and the configuration as they were then,
        the statuses as they were then too (the next status reads update them).
        False (nothing changed) when the cache does not fit; then initialize().
        Check it later with check_initialization().
        """
        if not cache or cache.get("version") != INIT_CACHE_VERSION or not cache.get("answers"):
            return False
        async with self._lock:
            self._protocol.start_replay(cache["answers"])
            try:
                found = await self._discover()
            except (ReplayMiss, ValueError, KeyError, IndexError):
                return False
            finally:
                self._protocol.stop_replay()
            self._apply(found)
            self._init_cache = cache
            return True

    async def check_initialization(self) -> bool:
        """
        The discovery read again from the panel (the client keeps what it has):
        True when terminals, names and configuration are the same as now.
        init_cache is updated with the new answers either way.
        The client lock is not held: the other requests (status reads,
        commands) go on between these reads.
        """
        self._protocol.start_recording()
        try:
            found = await self._discover()
        finally:
            recorded = self._protocol.stop_recording()
        old = (self._init_cache or {}).get("answers") or {}
        self._init_cache = {"version": INIT_CACHE_VERSION, "answers": recorded}
        # memory (names, configuration): every read of the cache gives the same bytes
        same_memory = all(recorded.get(k) == v for k, v in old.items() if k.startswith("READ:"))
        same_terminals = {i: type(t).__name__ for i, t in found["terminals"].items()} == \
            {i: type(t).__name__ for i, t in (self._terminals or {}).items()}
        return same_memory and same_terminals and (found["serial_number"], found["firmware"]) == \
            (self._serial_number, self._firmware)

    @property
    def init_cache(self) -> dict | None:
        """The recorded discovery answers (no PIN), JSON-safe, for initialize_cached()."""
        return self._init_cache

    async def _discover(self) -> dict:
        serial_number, firmware, model = await get_panel_info(self._protocol)

        # The id of a double zone's second zone depends on the firmware.
        zone_1_id_offset = get_zone_1_id_offset(firmware)
        terminals = await initialize_terminals(
            self._protocol, self._pin, zone_1_id_offset, firmware,
        )

        zone_to_terminal: dict[int, int] = {}
        zones: dict[int, Zone] = {}
        outputs: dict[int, Output] = {}
        single_zones: dict[int, SingleZone] = {}
        double_zones: dict[int, DoubleZone] = {}

        for terminal_id, terminal in terminals.items():
            if isinstance(terminal, ZoneTerminal):
                if isinstance(terminal, SingleZone):
                    single_zones[terminal_id] = terminal
                elif isinstance(terminal, DoubleZone):
                    double_zones[terminal_id] = terminal
                for zone in terminal.zones:
                    zone_to_terminal[zone.zone_id] = terminal_id
                    zones[zone.zone_id] = zone
            if isinstance(terminal, Output):
                outputs[terminal_id] = terminal

        zone_ids_by_partition = get_zone_ids_by_partition(zones)
        partitions = await initialize_partitions(
            protocol = self._protocol,
            zone_ids_by_partition = zone_ids_by_partition,
            pin = self._pin,
        )

        zone_terminals: dict[int, ZoneTerminal] = {**single_zones, **double_zones}

        ### Intervals creation
        terminal_intervals = make_intervals(sorted(terminals))
        output_intervals = make_intervals(sorted(outputs))
        single_zone_intervals = make_intervals(sorted(single_zones))
        double_zone_intervals = make_intervals(sorted(double_zones))
        zone_terminal_intervals = make_intervals(sorted(zone_terminals))

        return {
            "serial_number": serial_number,
            "firmware": firmware,
            "model": model,
            "terminals": terminals,
            "terminal_intervals": terminal_intervals,
            "zone_to_terminal": zone_to_terminal,
            "zone_1_id_offset": zone_1_id_offset,
            "zones": zones,
            "outputs": outputs,
            "output_intervals": output_intervals,
            "single_zones": single_zones,
            "single_zone_intervals": single_zone_intervals,
            "double_zones": double_zones,
            "double_zone_intervals": double_zone_intervals,
            "zone_terminals": zone_terminals,
            "zone_terminal_intervals": zone_terminal_intervals,
            "partitions": partitions,
        }

    def _apply(self, found: dict) -> None:
        self._serial_number = found["serial_number"]
        self._firmware = found["firmware"]
        self._model = found["model"]
        self._terminals = found["terminals"]
        self._terminal_intervals = found["terminal_intervals"]
        self._zone_to_terminal = found["zone_to_terminal"]
        self._zone_1_id_offset = found["zone_1_id_offset"]
        self._zones = found["zones"]
        self._outputs = found["outputs"]
        self._output_intervals = found["output_intervals"]
        self._single_zones = found["single_zones"]
        self._single_zone_intervals = found["single_zone_intervals"]
        self._double_zones = found["double_zones"]
        self._double_zone_intervals = found["double_zone_intervals"]
        self._zone_terminals = found["zone_terminals"]
        self._zone_terminal_intervals = found["zone_terminal_intervals"]
        self._partitions = found["partitions"]
        self._initialized = True

    async def ensure_initialized(self) -> None:
        """
        Performs full panel discovery via initialize() only if the client
        hasn't been initialized yet; otherwise does nothing.

        Handy for callers (e.g. a Home Assistant coordinator's first refresh)
        that don't want to track initialization state themselves and can
        just call this unconditionally before every operation.

        Note: if this is awaited concurrently from multiple coroutines before
        the first initialize() has completed, more than one of them may
        observe is_initialized as False and each call initialize() in turn -
        harmless (initialize() is idempotent and re-acquires the lock each
        time) but wasteful. Prefer calling this once during setup rather than
        from every hot-path method if that matters to you.
        """
        if not self._initialized:
            await self.initialize()

    ###
    ### Updates
    ###
    async def update_status(self) -> None:
        await self.update_terminals()
        await self.update_partitions()

    # Operator
    async def _update_terminals_by_intervals(
            self,
            terminals: dict[int, Terminal],
            intervals: list[Interval]
    ) -> None:
        self._require_initialized()

        async with self._lock:
            await update_terminal_statuses(
                self._protocol, terminals, intervals, self._pin,
            )

    async def update_terminals(self) -> MappingProxyType[int, Terminal]:
        await self._update_terminals_by_intervals(
            self._terminals,
            self._terminal_intervals,
        )
        return self.terminals

    async def update_zone_terminals(self) -> MappingProxyType[int, ZoneTerminal]:
        await self._update_terminals_by_intervals(
            self._zone_terminals,
            self._zone_terminal_intervals,
        )
        return self.zone_terminals

    async def update_single_zones(self) -> MappingProxyType[int, SingleZone]:
        await self._update_terminals_by_intervals(
            self._single_zones,
            self._single_zone_intervals,
        )
        return self.single_zones

    async def update_double_zones(self) -> MappingProxyType[int, DoubleZone]:
        await self._update_terminals_by_intervals(
            self._double_zones,
            self._double_zone_intervals,
        )
        return self.double_zones

    async def update_outputs(self) -> MappingProxyType[int, Output]:
        await self._update_terminals_by_intervals(
            self._outputs,
            self._output_intervals,
        )
        return self.outputs

    async def update_partitions(self) -> MappingProxyType[int, Partition]:
        self._require_initialized()

        async with self._lock:
            await update_partition_statuses(
                self._protocol, self._partitions, self._pin,
            )

        return self.partitions

    def get_terminal_id_from_zone_id(self, zone_id: int) -> int:
        try:
            return self._zone_to_terminal[zone_id]
        except KeyError:
            raise KeyError(f"Unknown zone id: {zone_id}") from None

    def _require_initialized(self) -> None:
        if not self._initialized:
            raise NotInitializedError(
                "Client.initialize() must be awaited before this operation is available."
            )


    ###
    ### Read properties
    ###
    @property
    def panel_info(self) -> tuple[str, str, str] | None:
        """:return: (serial_number, firmware, model), or None if not initialised yet."""
        if not self._initialized:
            return None

        return self._serial_number, self._firmware, self._model

    @property
    def firmware_major(self) -> str:
        """"4" for firmware 4.07 and the like; empty if not initialised yet."""
        info = self.panel_info
        return (info[1] or "").strip().split(".", 1)[0] if info else ""

    @property
    def terminals(self) -> MappingProxyType[int, Terminal]:
        """:return: Read-only view of all terminals, keyed by terminal ID."""
        return MappingProxyType(self._terminals)

    @property
    def partitions(self) -> MappingProxyType[int, Partition]:
        """:return: Read-only view of all partitions, keyed by partition ID."""
        return MappingProxyType(self._partitions)

    @property
    def outputs(self) -> MappingProxyType[int, Output]:
        """:return: Terminals that are outputs, keyed by terminal ID."""
        return MappingProxyType(self._outputs)

    @property
    def single_zones(self) -> MappingProxyType[int, SingleZone]:
        """:return: Terminals that are single zones, keyed by terminal ID."""
        return MappingProxyType(self._single_zones)

    @property
    def double_zones(self) -> MappingProxyType[int, DoubleZone]:
        """:return: Terminals that are double zones, keyed by terminal ID."""
        return MappingProxyType(self._double_zones)

    @property
    def zones(self) -> MappingProxyType[int, Zone]:
        """:return: All zones (from single and double-zone terminals), keyed by zone ID."""
        return MappingProxyType(self._zones)

    @property
    def zone_terminals(self) -> MappingProxyType[int, ZoneTerminal]:
        """:return: All zone terminals, keyed by zone ID."""
        return MappingProxyType(self._zone_terminals)

    def get_terminal(self, terminal_id: int) -> Terminal | None:
        return self._terminals.get(terminal_id)

    def get_output(self, terminal_id: int) -> Output | None:
        return self._outputs.get(terminal_id)

    def get_partition(self, partition_id: int) -> Partition | None:
        return self._partitions.get(partition_id)

    def get_zone(self, zone_id: int) -> Zone | None:
        return self._zones.get(zone_id)

    def get_single_zone(self, terminal_id: int) -> SingleZone | None:
        return self._single_zones.get(terminal_id)

    def get_double_zone(self, terminal_id: int) -> DoubleZone | None:
        return self._double_zones.get(terminal_id)


    ###
    ### Set output
    ###
    async def set_output(
            self,
            output_id: int,
            state: bool,
    ) -> None:
        """Turns an output on or off."""
        self._require_initialized()
        if output_id not in self._outputs:
            raise KeyError(f"Unknown output id: {output_id}")

        async with self._lock:
            await set_output_status(
                self._protocol, output_id, state, self._pin,
            )

    ###
    ### Set zone bypass
    ###
    async def set_zone_bypass(
            self,
            zone_id: int,
            bypass: bool,
    ) -> None:
        """Enables or disables bypass on a single zone."""
        self._require_initialized()
        if zone_id not in self._zones:
            raise KeyError(f"Unknown zone id: {zone_id}")

        # The panel does not accept the id of a double zone's second zone here:
        # it is addressed with its terminal id (see set_zone_bypass).
        second_zone_of_terminal = zone_id >= self._zone_1_id_offset
        if second_zone_of_terminal:
            zone_id = self._zone_to_terminal[zone_id]

        async with self._lock:
            await set_zone_bypass(
                self._protocol, zone_id, bypass, self._pin, second_zone_of_terminal,
            )

    async def set_all_zone_bypasses(
            self,
            bypass: bool,
    ) -> None:
        """Enables or disables bypass on every zone that isn't already in that state.
        Unknown state is updated.
        The state considered is the one the client has when the function is called."""
        self._require_initialized()
        for zone in self._zones.values():
            if zone.zone_status is not None and zone.zone_status.bypass == bypass:
                continue
            await self.set_zone_bypass(zone.zone_id, bypass)


    ###
    ### Set partition arming status
    ###
    async def set_partition_arming_statuses(
            self,
            arming_statuses: dict[int, ArmingStatus],
    ) -> None:
        """Sets the arming status of one or more partitions in a single command."""
        self._require_initialized()
        missing = arming_statuses.keys() - self._partitions.keys()
        if missing:
            raise KeyError(f"Unknown partition id(s): {sorted(missing)}")

        async with self._lock:
            await set_partition_arming_statuses(
                self._protocol, arming_statuses, self._pin,
            )

    async def set_partition_arming_status(
            self,
            partition_id: int,
            arming_status: ArmingStatus,
    ) -> None:
        """Sets the arming status of a single partition."""
        await self.set_partition_arming_statuses({partition_id: arming_status})


    async def set_all_partitions_arming_status(
            self,
            arming_status: ArmingStatus,
    ) -> None:
        """Sets an arming status of all partitions in a single command."""
        self._require_initialized()

        arming_statuses = {
            partition_id: arming_status
            for partition_id in self._partitions
        }

        await self.set_partition_arming_statuses(arming_statuses)

    async def disarm_all_partitions(
            self,
    ) -> None:
        """Convenience wrapper to disarm all partitions."""
        await self.set_all_partitions_arming_status(ArmingStatus.DISARMED)


    ###
    ### Reset partition memory
    ###
    async def reset_partition_memories(
            self,
            partition_ids: set[int],
    ) -> None:
        """Clears alarm memory for the given partitions."""
        self._require_initialized()
        missing = partition_ids - self._partitions.keys()
        if missing:
            raise KeyError(f"Unknown partition id(s): {sorted(missing)}")

        async with self._lock:
            await reset_partition_memories(
                self._protocol, partition_ids, self._pin,
            )

    async def reset_partition_memory(
            self,
            partition_id: int,
    ) -> None:
        """Clears alarm memory for the given partition."""
        await self.reset_partition_memories({partition_id})

    async def reset_all_partition_memories(
            self,
    ) -> None:
        """Convenience wrapper to clear memory for all partitions."""
        self._require_initialized()
        await self.reset_partition_memories(set(self._partitions))


    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    ### Special methods
    ###
    ### Terminal resistances (live kΩ, as Prime/STUDIO "Tempo reale")
    ###
    async def _read_locked(self, address: int, length: int) -> bytes:
        # one lock per read, so zone polling is not held up by a long sequence
        async with self._lock:
            return await self._protocol.read_memory(address, length)

    async def get_line_settings(self, terminal_ids=None) -> dict[int, LineSetting]:
        """Thresholds and balancing of the wired zone terminals.

        ``terminal_ids`` defaults to every zone terminal. Read once and keep:
        they change only when the panel is reprogrammed. Empty on a firmware
        whose memory layout is not the one these records were found on.
        """
        self._require_initialized()
        if terminal_ids is None:
            terminal_ids = self._zone_terminals.keys()
        return await get_line_settings(
            self._read_locked, terminal_ids, line_settings_base(self._firmware),
        )

    async def get_terminal_resistances(self, terminal_ids) -> dict[int, int]:
        """{terminal_id: ohm}: one read for the panel, one per expansion."""
        self._require_initialized()
        return await get_terminal_resistances(
            self._read_locked, terminal_ids, panel_resistances_address(self._firmware),
        )

    ###
    ### Wireless devices (Air2 receivers)
    ###
    async def get_radio_devices(self) -> dict[int, RadioDevice]:
        """{terminal_id: RadioDevice} for the enrolled wireless zone devices.

        Read once and keep. Empty on firmwares whose table isn't known yet.
        """
        self._require_initialized()
        return await get_radio_devices(self._read_locked, radio_devices_address(self._firmware))

    async def get_radio_status(self, terminal_ids) -> dict[int, RadioStatus]:
        """{terminal_id: RadioStatus}: wireless field (0..7) and battery (%)."""
        self._require_initialized()
        return await get_radio_status(self._read_locked, terminal_ids)

    ###
    ### Thermostats (temperature sensors)
    ###
    async def get_thermostat_labels(self) -> tuple[dict[int, str], dict[int, str]]:
        """(keypad labels, sensor labels): the names thermostats take."""
        async with self._lock:
            return await get_thermostat_labels(self._protocol, self.firmware_major)

    async def get_thermostats(
            self,
            labels: tuple[dict[int, str], dict[int, str]] | None = None,
    ) -> dict[int, Thermostat]:
        """Every thermostat present, with its name and temperature.

        Pass the result of get_thermostat_labels() to skip re-reading the names.
        """
        keypad, sensor = labels if labels is not None else await self.get_thermostat_labels()
        async with self._lock:
            temperatures = await get_thermostat_temperatures(self._protocol, self.firmware_major)
        return {
            index: Thermostat(index, thermostat_name(index, keypad, sensor), temperature)
            for index, temperature in temperatures.items()
        }

    ###
    ### Thermostat programming (mode, season, set points, programs)
    ###
    async def _thermostat_table(self) -> int:
        if self._thermostat_table_address is None:
            table = await self._read_locked(climate.ADDRESS_TABLE, climate.ADDRESS_TABLE_LENGTH)
            address = climate.thermostat_table_address(table)
            if address is None:
                raise ValueError("The thermostat table is not in this panel's address table")
            self._thermostat_table_address = address
        return self._thermostat_table_address

    async def get_thermostat_programs(self, indexes=None) -> dict[int, climate.ThermostatProgram]:
        """{index: ThermostatProgram}: mode, season, manual set point and the
        daily/weekly programs, for ``indexes`` (default every thermostat with
        a temperature; pass get_thermostats().keys() to skip that read)."""
        if indexes is None:
            async with self._lock:
                indexes = list(await get_thermostat_temperatures(self._protocol, self.firmware_major))
        indexes = sorted(indexes)
        if not indexes:
            return {}
        base = await self._thermostat_table()
        programs: dict[int, climate.ThermostatProgram] = {}
        for index in indexes:
            # one record each: the thermostats are usually few and far apart
            raw = await self._read_locked(
                climate.thermostat_record_address(base, index), climate.THERMOSTAT_RECORD_SIZE,
            )
            program = climate.parse_thermostat_program(index, raw)
            if program is not None:
                programs[index] = program
        return programs

    async def _write_thermostat(self, index: int, write: tuple[int, bytes]) -> climate.ThermostatProgram:
        offset, data = write
        base = await self._thermostat_table()
        record = climate.thermostat_record_address(base, index)
        async with self._lock:
            await self._protocol.write_memory(record + offset, data)
        raw = await self._read_locked(record, climate.THERMOSTAT_RECORD_SIZE)
        program = climate.parse_thermostat_program(index, raw)
        if program is None or raw[offset:offset + len(data)] != data:
            raise ConnectionError(f"Thermostat {index}: the write did not stick")
        return program

    async def set_thermostat_mode(self, index: int, mode: str) -> climate.ThermostatProgram:
        """off, manual, daily, weekly or antifreeze; returns the record read back."""
        return await self._write_thermostat(index, climate.mode_write(mode))

    async def set_thermostat_season(self, index: int, season: str) -> climate.ThermostatProgram:
        """winter (heating) or summer (cooling)."""
        return await self._write_thermostat(index, climate.season_write(season))

    async def set_thermostat_manual(self, index: int, celsius: float) -> climate.ThermostatProgram:
        """The manual set point, 10.0..35.5 °C."""
        return await self._write_thermostat(index, climate.manual_write(celsius))

    async def set_thermostat_daily(self, index: int, set_points) -> climate.ThermostatProgram:
        """The daily program: 24 set points, one per hour from 00:00."""
        return await self._write_thermostat(index, climate.daily_write(set_points))

    async def set_thermostat_weekly_day(self, index: int, day: int, set_points) -> climate.ThermostatProgram:
        """One day (0 = Monday) of the weekly program: 24 set points."""
        return await self._write_thermostat(index, climate.weekly_write(day, set_points))

    ###
    ### Shutters ("Modulo tapparella Smart")
    ###
    async def set_shutter_positions(self, moves) -> None:
        """Move shutter modules: ``moves`` is a list of (module, position),
        position 0 (closed), 25, 50, 75 or 100 (open). One command for all,
        with the user code, as the Inim app does."""
        data = climate.blind_command_data(moves)
        async with self._lock:
            await self._protocol.execute_command_with_pin(
                CommandOperation.ACTIVATE_MULTIPLE_OUTPUTS, data, self._pin,
                response_payload_data_length = climate.MULTIPLE_OUTPUTS_ANSWER_LENGTH,
            )

    async def set_shutter_position(self, module: int, position: int) -> None:
        """Move one shutter module to 0, 25, 50, 75 or 100."""
        await self.set_shutter_positions([(module, position)])

    ###
    ### Icons (the keypads' pictures, 80 of 20 x 16 pixels)
    ###
    async def _icon_table(self) -> int:
        if self._icon_table_address is None:
            table = await self._read_locked(climate.ADDRESS_TABLE, icon_table.icon_address_table_length())
            address = icon_table.icon_table_address(table)
            if address is None:
                raise ValueError("The icon table is not in this panel's address table")
            self._icon_table_address = address
        return self._icon_table_address

    async def get_icons(self) -> dict[int, icon_table.Icon]:
        """{number (1..80): pixels}, rows of booleans (True = lit)."""
        base = await self._icon_table()
        raw = await self._read_locked(base, icon_table.ICON_COUNT * icon_table.ICON_SIZE)
        return icon_table.parse_icons(raw)

    async def get_icon_users(self, scenario_ids, output_ids) -> dict[int, list[tuple[str, int]]]:
        """{icon number: [("scenario", id) | ("output_on", id) | ("output_off", id)
        | ("shortcut", n)]}: which scenarios, outputs and keypad shortcuts show
        each icon."""
        table = await self._read_locked(climate.ADDRESS_TABLE, icon_table.icon_users_address_table_length())
        scenarios: dict[int, int] = {}
        scenario_ids = sorted(scenario_ids)
        base = icon_table.table_address(table, icon_table.SCENARIO_TABLE_ENTRY)
        if base is not None and scenario_ids:
            raw = await self._read_locked(base, scenario_ids[-1] * icon_table.SCENARIO_RECORD_SIZE)
            scenarios = icon_table.scenario_icons(raw, scenario_ids)
        outputs: dict = {}
        output_ids = sorted(output_ids)
        on_base = icon_table.table_address(table, icon_table.OUTPUT_ICON_ON_ENTRY)
        off_base = icon_table.table_address(table, icon_table.OUTPUT_ICON_OFF_ENTRY)
        if on_base is not None and off_base is not None and output_ids:
            length = output_ids[-1] + 1
            outputs = icon_table.output_icons(
                await self._read_locked(on_base, length), await self._read_locked(off_base, length), output_ids,
            )
        shortcuts: dict[int, int] = {}
        shortcut_base = icon_table.table_address(table, icon_table.SHORTCUT_TABLE_ENTRY)
        if shortcut_base is not None:
            shortcuts = icon_table.shortcut_icons(await self._read_locked(shortcut_base, icon_table.SHORTCUT_COUNT))
        return icon_table.icon_users(scenarios, outputs, shortcuts)

    async def set_icon(self, number: int, pixels) -> icon_table.Icon:
        """Draw icon ``number`` (1..80): 16 rows of 20 pixels (truthy = lit).
        Returns the icon read back."""
        data = icon_table.encode_icon(pixels)
        address = icon_table.icon_address(await self._icon_table(), number)
        async with self._lock:
            await self._protocol.write_memory(address, data)
        raw = await self._read_locked(address, icon_table.ICON_SIZE)
        if raw != data:
            raise ConnectionError(f"Icon {number}: the write did not stick")
        return icon_table.parse_icon(raw)

    def __repr__(self) -> str:
        return (
            f"Client(host={self._protocol!r}, initialized={self._initialized}, "
            f"connected={self.is_connected})"
        )