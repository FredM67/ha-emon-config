"""A serial port that lives in memory, for the port session tests."""
import asyncio


class _FakeWriter:
    """The writing half of the fake port."""

    def __init__(self, port: "FakePort") -> None:
        self._port = port

    def write(self, data: bytes) -> None:
        if self._port.fail_write is not None:
            raise self._port.fail_write
        self._port.written.append(bytes(data))

    async def drain(self) -> None:
        if self._port.fail_drain is not None:
            raise self._port.fail_drain

    def close(self) -> None:
        self._port.closed = True


class FakePort:
    """Stands in for serialx.open_serial_connection and the device behind it."""

    def __init__(self) -> None:
        self.fail_open: Exception | None = None
        self.open_count = 0
        self.written: list[bytes] = []
        self.closed = False
        self.fail_write: Exception | None = None
        self.fail_drain: Exception | None = None
        # Set to an event to keep open() pending until the event is set
        self.gate: asyncio.Event | None = None
        self._reader: asyncio.StreamReader | None = None

    async def open(self, url: str) -> tuple[asyncio.StreamReader, _FakeWriter]:
        self.open_count += 1
        if self.gate is not None:
            await self.gate.wait()
        if self.fail_open is not None:
            raise self.fail_open
        self.closed = False
        self._reader = asyncio.StreamReader()
        return self._reader, _FakeWriter(self)

    @property
    def is_open(self) -> bool:
        """Whether a port that was opened has not been closed again."""
        return self._reader is not None and not self.closed

    def feed(self, data: bytes) -> None:
        """Send bytes from the device."""
        self._reader.feed_data(data)

    def drop(self) -> None:
        """Lose the port: end of stream."""
        self._reader.feed_eof()

    def fail_read(self, err: Exception) -> None:
        """Lose the port: the next read raises."""
        self._reader.set_exception(err)
