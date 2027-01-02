"""Test the port session that shares a serial port between panels."""
import asyncio
from unittest.mock import MagicMock, patch

import pytest

from pytest_homeassistant_custom_component.common import async_fire_time_changed

from homeassistant.core import HomeAssistant

from custom_components.emontx_config.port import (
    MAX_LINE_BYTES,
    SERVICE_SUBSCRIBER,
    PortError,
    PortManager,
    PortSession,
)

from .fake_port import FakePort

URL = "esphome-hass://esphome/abc?port_name=emontx"


def make(hass: HomeAssistant) -> tuple[FakePort, PortSession]:
    fake = FakePort()
    return fake, PortSession(hass, URL, fake.open)


async def pass_time(hass: HomeAssistant, freezer, seconds: float) -> None:
    freezer.tick(seconds)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def subscribed(hass: HomeAssistant, session: PortSession, subscriber="a"):
    """Subscribe, wait for the port, return the messages and the unsubscribe."""
    seen = []
    unsubscribe = session.async_subscribe(subscriber, seen.append)
    await hass.async_block_till_done()
    return seen, unsubscribe


def lines(seen: list) -> list[str]:
    return [message["line"] for message in seen if message["type"] == "line"]


def status(connected: bool, reason: str | None = None) -> dict:
    return {"type": "status", "connected": connected, "reason": reason}


async def test_opens_on_first_subscriber_only(hass):
    fake, session = make(hass)
    assert fake.open_count == 0
    seen = []
    session.async_subscribe("a", seen.append)
    await hass.async_block_till_done()
    assert fake.open_count == 1
    assert seen == [status(False), status(True)]
    late = []
    session.async_subscribe("b", late.append)
    await hass.async_block_till_done()
    assert fake.open_count == 1
    assert late == [status(True)]
    await session.async_close()


async def test_lines_reach_every_subscriber(hass):
    fake, session = make(hass)
    seen_a, _ = await subscribed(hass, session, "a")
    seen_b, _ = await subscribed(hass, session, "b")

    fake.feed(b'{"MSG":1}\r\nsec')
    await hass.async_block_till_done()
    fake.feed(b"ond\r\n\r\nbare LF\n")
    await hass.async_block_till_done()

    expected = [
        {"type": "line", "line": '{"MSG":1}'},
        {"type": "line", "line": "second"},
        {"type": "line", "line": "bare LF"},
    ]
    assert [m for m in seen_a if m["type"] == "line"] == expected
    assert [m for m in seen_b if m["type"] == "line"] == expected
    await session.async_close()


async def test_closes_10_s_after_last_subscriber(hass, freezer):
    fake, session = make(hass)
    _, unsubscribe_a = await subscribed(hass, session, "a")
    _, unsubscribe_b = await subscribed(hass, session, "b")

    unsubscribe_a()
    await pass_time(hass, freezer, 11)
    assert fake.closed is False
    assert session.connected is True

    unsubscribe_b()
    unsubscribe_b()
    await pass_time(hass, freezer, 9)
    assert fake.closed is False
    await pass_time(hass, freezer, 2)
    assert fake.closed is True
    assert session.connected is False

    seen, _ = await subscribed(hass, session)
    assert fake.open_count == 2
    assert seen == [status(False), status(True)]
    await session.async_close()


async def test_resubscribe_within_delay_keeps_port(hass, freezer):
    fake, session = make(hass)
    _, unsubscribe = await subscribed(hass, session)

    unsubscribe()
    await pass_time(hass, freezer, 5)
    await subscribed(hass, session)
    await pass_time(hass, freezer, 11)

    assert fake.open_count == 1
    assert fake.closed is False
    await session.async_close()


async def test_lost_port_reports_disconnected(hass):
    fake, session = make(hass)
    seen, _ = await subscribed(hass, session)

    fake.drop()
    await hass.async_block_till_done()

    assert seen[-1] == status(False, "connection closed")
    assert session.connected is False
    assert fake.closed is True
    late, _ = await subscribed(hass, session, "b")
    assert late == [status(False, "connection closed")]
    assert fake.open_count == 1
    await session.async_close()


async def test_open_failure_reports_reason(hass):
    fake, session = make(hass)
    fake.fail_open = OSError("device unavailable")
    seen, _ = await subscribed(hass, session)

    assert seen == [status(False), status(False, "device unavailable")]
    assert session.connected is False
    await session.async_close()


async def test_send_writes_command_and_lf(hass):
    fake, session = make(hass)
    await subscribed(hass, session)

    await session.async_send("a", "l")
    await session.async_send("a", "x" * 63)

    assert fake.written == [b"l\n", b"x" * 63 + b"\n"]
    await session.async_close()


@pytest.mark.parametrize(
    "command", ["", "x" * 64, "caf\u00e9", "a\nb", "a\rb", "\t"]
)
async def test_invalid_command(hass, command):
    fake, session = make(hass)
    await subscribed(hass, session)

    with pytest.raises(PortError) as err:
        await session.async_send("a", command)

    assert err.value.code == "invalid_command"
    assert fake.written == []
    await session.async_close()


async def test_send_without_open_port(hass):
    fake, session = make(hass)

    with pytest.raises(PortError) as err:
        await session.async_send("a", "l")

    assert err.value.code == "not_open"
    assert fake.written == []


async def test_confirmation_guard(hass, freezer):
    fake, session = make(hass)
    await subscribed(hass, session)

    async def refused(subscriber):
        with pytest.raises(PortError) as err:
            await session.async_send(subscriber, "y")
        assert err.value.code == "confirmation_refused"

    await session.async_send("a", "z")
    await refused("b")
    assert fake.written == [b"z\n"]
    await session.async_send("a", "y")
    assert fake.written == [b"z\n", b"y\n"]

    await session.async_send("a", "z")
    freezer.tick(31)
    await session.async_send("b", "y")
    assert fake.written[-1] == b"y\n"

    await session.async_send(SERVICE_SUBSCRIBER, "z")
    written = len(fake.written)
    await refused("a")
    assert len(fake.written) == written
    await session.async_send(SERVICE_SUBSCRIBER, "y")
    assert len(fake.written) == written + 1
    await session.async_close()


async def test_garbage_and_overlong_line(hass):
    fake, session = make(hass)
    seen, _ = await subscribed(hass, session)

    fake.feed(b"\xff\xfe ok\r\n")
    await hass.async_block_till_done()
    assert len(lines(seen)) == 1
    assert "ok" in lines(seen)[0]

    seen.clear()
    fake.feed(b"x" * 5000)
    await hass.async_block_till_done()
    fake.feed(b"\r\nnext\r\n")
    await hass.async_block_till_done()
    assert lines(seen) == ["next"]

    # The same run arriving whole, with its line end, is dropped too
    seen.clear()
    fake.feed(b"x" * 5000 + b"\r\nafter\r\n")
    await hass.async_block_till_done()
    assert lines(seen) == ["after"]
    await session.async_close()


async def test_wait_connected(hass):
    fake, session = make(hass)

    with pytest.raises(PortError) as err:
        await session.async_wait_connected(0.01)
    assert err.value.code == "not_open"

    session.async_subscribe("a", [].append)
    await session.async_wait_connected(1)
    assert session.connected is True
    await session.async_close()


async def test_close_tells_subscribers(hass, freezer):
    fake, session = make(hass)
    seen, unsubscribe = await subscribed(hass, session)

    await session.async_close()
    unsubscribe()

    assert fake.closed is True
    assert seen[-1] == status(False)


async def test_manager_keeps_one_session_per_url(hass):
    fake = FakePort()
    manager = PortManager(hass, fake.open)
    session = manager.async_session(URL)
    assert manager.async_session(URL) is session
    assert manager.async_session(URL + "2") is not session
    await subscribed(hass, session)

    await manager.async_close()

    assert fake.closed is True
    assert manager.async_session(URL) is not session


async def test_default_open_uses_the_device_baud_rate(hass):
    # autospec: a call that the real function would reject fails here too
    with patch(
        "serialx.async_serial.create_serial_connection", autospec=True
    ) as create:
        create.return_value = (MagicMock(), MagicMock())
        session = PortManager(hass).async_session(URL)
        await subscribed(hass, session)

        assert session.connected is True
        assert create.call_args.kwargs == {"url": URL, "baudrate": 115200}
        await session.async_close()


@pytest.mark.parametrize("command", [" y", "y ", "  y  ", "yes"])
async def test_confirmation_guard_ignores_spaces(hass, command):
    fake, session = make(hass)
    await subscribed(hass, session)
    await session.async_send("a", "z")

    with pytest.raises(PortError) as err:
        await session.async_send("b", command)

    assert err.value.code == "confirmation_refused"
    assert fake.written == [b"z\n"]
    await session.async_close()


async def test_blank_command_does_not_change_the_last_sender(hass):
    fake, session = make(hass)
    await subscribed(hass, session)
    await session.async_send("a", "z")

    with pytest.raises(PortError) as err:
        await session.async_send("b", " ")
    assert err.value.code == "invalid_command"

    with pytest.raises(PortError) as err:
        await session.async_send("b", "y")
    assert err.value.code == "confirmation_refused"
    assert fake.written == [b"z\n"]
    await session.async_close()


async def test_failing_listener_is_isolated(hass, caplog):
    fake, session = make(hass)

    def broken(message):
        raise RuntimeError("listener is broken")

    session.async_subscribe("a", broken)
    seen, _ = await subscribed(hass, session, "b")

    fake.feed(b"one\r\ntwo\r\n")
    await hass.async_block_till_done()

    assert seen[0] == status(True)
    assert lines(seen) == ["one", "two"]
    assert session.connected is True
    assert fake.closed is False
    assert "listener is broken" in caplog.text
    await session.async_close()


@pytest.mark.parametrize("split", [False, True])
async def test_line_of_maximum_length(hass, split):
    fake, session = make(hass)
    seen, _ = await subscribed(hass, session)
    line = "x" * MAX_LINE_BYTES

    fake.feed(line.encode() + b"\r" + (b"" if split else b"\n"))
    await hass.async_block_till_done()
    if split:
        fake.feed(b"\n")
        await hass.async_block_till_done()

    assert lines(seen) == [line]
    await session.async_close()


async def test_exception_without_text_is_logged_by_name(hass, caplog):
    fake, session = make(hass)
    fake.fail_open = TimeoutError()
    await subscribed(hass, session)

    assert f"Could not open {URL}: TimeoutError" in caplog.text
    await session.async_close()


async def test_second_subscriber_while_opening(hass):
    fake, session = make(hass)
    fake.gate = asyncio.Event()
    seen_a, _ = await subscribed(hass, session, "a")
    seen_b, _ = await subscribed(hass, session, "b")

    fake.gate.set()
    await hass.async_block_till_done()

    assert fake.open_count == 1
    assert seen_a == [status(False), status(True)]
    assert seen_b == [status(False), status(True)]
    await session.async_close()


@pytest.mark.parametrize("open_finishes", [False, True])
async def test_close_while_opening(hass, open_finishes):
    fake, session = make(hass)
    fake.gate = asyncio.Event()
    seen, _ = await subscribed(hass, session)

    # The open may be done but not yet resumed when the close arrives
    if open_finishes:
        fake.gate.set()
    await session.async_close()
    fake.gate.set()
    await hass.async_block_till_done()

    assert fake.is_open is False
    assert session.connected is False
    assert seen == [status(False)]


async def test_idle_close_while_opening(hass, freezer):
    fake, session = make(hass)
    fake.gate = asyncio.Event()
    seen, unsubscribe = await subscribed(hass, session)

    unsubscribe()
    await pass_time(hass, freezer, 11)
    fake.gate.set()
    await hass.async_block_till_done()

    assert fake.is_open is False
    assert session.connected is False
    assert seen == [status(False)]

    # The next subscriber opens the port normally
    seen, _ = await subscribed(hass, session)
    assert fake.open_count == 2
    assert seen == [status(False), status(True)]
    await session.async_close()
