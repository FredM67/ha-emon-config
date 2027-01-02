"""The connection to a device's serial port, shared between the panels.

The port is open only while someone is subscribed. Every subscriber gets the
lines the device sends and the status of the port. A port that cannot be opened
or gets lost, as when the ESP restarts, is tried again.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime
import logging
from typing import Any

import serialx

from homeassistant.core import CALLBACK_TYPE, HassJob, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later

_LOGGER = logging.getLogger(__name__)

BAUD_RATE = 115200  # of the emonPi/Tx; opening the port reconfigures the UART
COMMAND_MAX_LENGTH = 63
CLOSE_DELAY = 10.0
REOPEN_INTERVAL = 5.0
CONFIRM_WINDOW = 30.0
MAX_LINE_BYTES = 4096
SERVICE_SUBSCRIBER = "service"  # identity of all service calls

OpenPort = Callable[
    [str], Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]]
]
Listener = Callable[[dict[str, Any]], None]


class PortError(HomeAssistantError):
    """A command could not be sent to the port."""

    def __init__(self, code: str, message: str) -> None:
        """Store the code: not_open, invalid_command or confirmation_refused."""
        super().__init__(message)
        self.code = code


async def _async_open_serial(
    url: str,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    return await serialx.open_serial_connection(url=url, baudrate=BAUD_RATE)


INVALID_COMMAND = (
    f"A command is 1 to {COMMAND_MAX_LENGTH} printable ASCII characters,"
    " not only spaces"
)


def is_valid_command(command: str) -> bool:
    """Return whether a command can be sent to the device."""
    return (
        bool(command.strip(" "))
        and len(command) <= COMMAND_MAX_LENGTH
        and all(" " <= char <= "~" for char in command)
    )


def _describe(err: Exception) -> str:
    """Return the text of an exception, or its class name if it has none."""
    return str(err) or type(err).__name__


class PortSession:
    """One serial port and the subscribers that share it."""

    def __init__(self, hass: HomeAssistant, url: str, open_port: OpenPort) -> None:
        """Initialize the session; nothing is opened yet."""
        self._hass = hass
        self._url = url
        self._open_port = open_port
        # Keyed per subscription: one subscriber may subscribe more than once
        self._listeners: dict[object, Listener] = {}
        self._task: asyncio.Task[None] | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._connected = asyncio.Event()
        self._reason: str | None = None
        self._cancel_close: CALLBACK_TYPE | None = None
        self._last_sender: object = None
        self._last_sent = float("-inf")

    @property
    def connected(self) -> bool:
        """Return whether the port is open."""
        return self._connected.is_set()

    @callback
    def async_subscribe(
        self, subscriber: object, listener: Listener
    ) -> CALLBACK_TYPE:
        """Add a listener and open the port if it is the first one.

        Returns the function that removes the listener again.
        """
        self._async_cancel_close()
        first = not self._listeners
        token = object()
        self._listeners[token] = listener
        self._async_call(listener, self._status_message())

        if first and (self._task is None or self._task.done()):
            self._task = self._hass.async_create_background_task(
                self._async_run(), f"emontx_config port {self._url}"
            )

        @callback
        def unsubscribe() -> None:
            if self._listeners.pop(token, None) is None or self._listeners:
                return
            self._cancel_close = async_call_later(
                self._hass,
                CLOSE_DELAY,
                HassJob(self._async_close_idle, cancel_on_shutdown=True),
            )

        return unsubscribe

    async def async_send(self, subscriber: object, command: str) -> None:
        """Write a command to the port, followed by LF."""
        if not is_valid_command(command):
            raise PortError("invalid_command", INVALID_COMMAND)
        # The device splits a command into words, so spaces around one do not
        # matter to it, and it ignores a blank line
        words = command.strip(" ")
        if self._writer is None:
            raise PortError("not_open", "The serial port is not open")
        # A "y" confirms the question the device asked last, which only the
        # sender of that command has seen coming
        now = self._hass.loop.time()
        if (
            words.startswith("y")
            and subscriber != self._last_sender
            and now - self._last_sent <= CONFIRM_WINDOW
        ):
            raise PortError(
                "confirmation_refused",
                "Another user sent the last command, so it is not yours to confirm",
            )

        try:
            self._writer.write(f"{command}\n".encode("ascii"))
            self._last_sender = subscriber
            self._last_sent = now
            await self._writer.drain()
        except Exception as err:
            message = f"Writing to the port failed: {_describe(err)}"
            raise PortError("not_open", message) from err

    async def async_wait_connected(self, timeout: float) -> None:
        """Wait until the port is open."""
        try:
            async with asyncio.timeout(timeout):
                await self._connected.wait()
        except TimeoutError as err:
            raise PortError("not_open", "The serial port did not open") from err

    async def async_close(self) -> None:
        """Close the port, tell the subscribers and drop them."""
        self._async_cancel_close()
        task = self._async_stop()
        # Sent even if the port was not open: a subscriber has to subscribe again
        self._connected.clear()
        self._reason = None
        self._async_publish(
            {"type": "status", "connected": False, "reason": "closed"}
        )
        self._listeners.clear()
        if task is not None:
            await asyncio.wait([task])

    async def _async_run(self) -> None:
        """Open the port again and again, as long as someone is subscribed."""
        while True:
            await self._async_run_once()
            await asyncio.sleep(REOPEN_INTERVAL)
            if not self._listeners:
                return

    async def _async_run_once(self) -> None:
        """Open the port and pass its lines on until it is lost."""
        try:
            reader, self._writer = await self._open_port(self._url)
        except Exception as err:
            # The retries fail alike, so only the first one is worth a warning
            _LOGGER.log(
                logging.DEBUG if self._reason == "unavailable" else logging.WARNING,
                "Could not open %s: %s",
                self._url,
                _describe(err),
            )
            self._async_set_status(False, "unavailable")
            return

        self._async_set_status(True)
        # The end of the stream is a loss as much as an error is: the ESPHome
        # transport ends it when the device disconnects on purpose, to restart
        cause = "connection closed"
        try:
            await self._async_read(reader)
        except Exception as err:
            cause = _describe(err)
        _LOGGER.warning("Lost %s: %s", self._url, cause)
        self._async_close_writer()
        self._async_set_status(False, "lost")

    async def _async_read(self, reader: asyncio.StreamReader) -> None:
        """Split the stream into lines until it ends."""
        buffer = b""
        overlong = False
        while chunk := await reader.read(1024):
            *complete, buffer = (buffer + chunk).split(b"\n")
            for raw in complete:
                # The end of an overlong run is not a line of its own
                if overlong:
                    overlong = False
                    continue
                raw = raw.removesuffix(b"\r")
                if raw and len(raw) <= MAX_LINE_BYTES:
                    self._async_publish(
                        {"type": "line", "line": raw.decode(errors="replace")}
                    )
            # The CR of a line end whose LF is still to come does not count
            if len(buffer.removesuffix(b"\r")) > MAX_LINE_BYTES:
                overlong = True
            if overlong:
                buffer = b""

    @callback
    def _async_publish(self, message: dict[str, Any]) -> None:
        for listener in list(self._listeners.values()):
            self._async_call(listener, message)

    @callback
    def _async_call(self, listener: Listener, message: dict[str, Any]) -> None:
        """Give a listener a message; its failure is not the port's."""
        try:
            listener(message)
        except Exception:
            _LOGGER.exception("A listener of %s failed", self._url)

    def _status_message(self) -> dict[str, Any]:
        return {"type": "status", "connected": self.connected, "reason": self._reason}

    @callback
    def _async_set_status(self, connected: bool, reason: str | None = None) -> None:
        """Record the status and tell the subscribers if it changed."""
        if connected == self.connected and reason == self._reason:
            return
        if connected:
            self._connected.set()
        else:
            self._connected.clear()
        self._reason = reason
        self._async_publish(self._status_message())

    @callback
    def _async_close_writer(self) -> None:
        if self._writer is not None:
            self._writer.close()
            self._writer = None

    @callback
    def _async_stop(self) -> asyncio.Task[None] | None:
        """Stop reading and release the port; return the cancelled task."""
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
        self._async_close_writer()
        return task

    @callback
    def _async_cancel_close(self) -> None:
        if self._cancel_close is not None:
            self._cancel_close()
            self._cancel_close = None

    @callback
    def _async_close_idle(self, _now: datetime) -> None:
        """Close the port that nobody listens to any more."""
        self._cancel_close = None
        self._async_stop()
        self._async_set_status(False)


class PortManager:
    """The port sessions of the integration, one per port."""

    def __init__(
        self, hass: HomeAssistant, open_port: OpenPort | None = None
    ) -> None:
        """Initialize the manager."""
        self._hass = hass
        self._open_port = open_port or _async_open_serial
        self._sessions: dict[str, PortSession] = {}

    @callback
    def async_session(self, url: str) -> PortSession:
        """Return the session of a port, creating it if needed."""
        if url not in self._sessions:
            self._sessions[url] = PortSession(self._hass, url, self._open_port)
        return self._sessions[url]

    async def async_close(self) -> None:
        """Close every port."""
        sessions, self._sessions = self._sessions, {}
        await asyncio.gather(*(session.async_close() for session in sessions.values()))
