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

    assert seen[-1] == status(False, "lost")
    assert session.connected is False
    assert fake.closed is True
    late, _ = await subscribed(hass, session, "b")
    assert late == [status(False, "lost")]
    assert fake.open_count == 1
    await session.async_close()


async def test_open_failure_reports_reason(hass):
    fake, session = make(hass)
    fake.fail_open = OSError("device unavailable")
    seen, _ = await subscribed(hass, session)

    assert seen == [status(False), status(False, "unavailable")]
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


@pytest.mark.parametrize("failing", ["fail_write", "fail_drain"])
async def test_failed_write_is_reported_to_the_sender(hass, failing):
    fake, session = make(hass)
    seen, _ = await subscribed(hass, session)
    seen.clear()
    setattr(fake, failing, OSError("broken pipe"))

    with pytest.raises(PortError, match="broken pipe") as err:
        await session.async_send("a", "l")

    assert err.value.code == "not_open"
    # Only the read side decides that the port is lost
    assert session.connected is True
    assert seen == []
    await session.async_close()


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
    assert seen[-1] == status(False, "closed")


async def test_close_tells_subscribers_of_a_port_that_is_not_open(hass):
    """A panel must subscribe again, even if its port was not open."""
    fake, session = make(hass)
    fake.fail_open = OSError("no device")
    seen, _ = await subscribed(hass, session)

    await session.async_close()

    assert seen[-1] == status(False, "closed")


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
    assert seen == [status(False), status(False, "closed")]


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


async def test_lost_port_is_reported_and_reopened(hass, freezer):
    fake, session = make(hass)
    seen, _ = await subscribed(hass, session)
    seen.clear()

    fake.drop()
    await hass.async_block_till_done()
    assert seen == [status(False, "lost")]
    with pytest.raises(PortError) as err:
        await session.async_send("a", "l")
    assert err.value.code == "not_open"

    await pass_time(hass, freezer, 4)
    assert fake.open_count == 1
    await pass_time(hass, freezer, 2)
    assert fake.open_count == 2
    assert seen[-1] == status(True)

    fake.feed(b"back\r\n")
    await hass.async_block_till_done()
    assert lines(seen) == ["back"]
    await session.async_send("a", "l")
    assert fake.written == [b"l\n"]
    await session.async_close()


async def test_half_a_line_does_not_survive_a_loss(hass, freezer):
    fake, session = make(hass)
    seen, _ = await subscribed(hass, session)

    fake.feed(b"half")
    await hass.async_block_till_done()
    fake.drop()
    await hass.async_block_till_done()
    await pass_time(hass, freezer, 6)
    fake.feed(b"whole\r\n")
    await hass.async_block_till_done()

    assert lines(seen) == ["whole"]
    await session.async_close()


async def test_failed_open_is_retried(hass, freezer, caplog):
    fake, session = make(hass)
    fake.fail_open = OSError("busy")
    seen, _ = await subscribed(hass, session)
    assert seen == [status(False), status(False, "unavailable")]

    await pass_time(hass, freezer, 6)
    assert fake.open_count == 2
    await pass_time(hass, freezer, 6)
    assert fake.open_count == 3
    # Neither told nor warned again while nothing changes
    assert len(seen) == 2
    warnings = [
        record
        for record in caplog.records
        if record.name.endswith(".port") and record.levelname == "WARNING"
    ]
    assert len(warnings) == 1

    fake.fail_open = None
    await pass_time(hass, freezer, 6)
    assert fake.open_count == 4
    assert seen[-1] == status(True)
    await session.async_close()


async def test_no_reopen_without_subscriber(hass, freezer):
    fake, session = make(hass)
    _, unsubscribe = await subscribed(hass, session)

    unsubscribe()
    fake.drop()
    await hass.async_block_till_done()
    for _ in range(4):
        await pass_time(hass, freezer, 5)

    assert fake.open_count == 1


async def test_retry_stops_when_the_last_subscriber_leaves(hass, freezer):
    fake, session = make(hass)
    fake.fail_open = OSError("busy")
    _, unsubscribe = await subscribed(hass, session)

    unsubscribe()
    for _ in range(4):
        await pass_time(hass, freezer, 6)
    assert fake.open_count == 1

    # The next subscriber does not wait for a retry
    fake.fail_open = None
    seen, _ = await subscribed(hass, session)
    assert fake.open_count == 2
    assert seen[-1] == status(True)
    await session.async_close()


async def test_resubscribe_while_waiting_to_reopen(hass, freezer):
    fake, session = make(hass)
    _, unsubscribe = await subscribed(hass, session)
    unsubscribe()
    fake.drop()
    await hass.async_block_till_done()

    await pass_time(hass, freezer, 2)
    seen, _ = await subscribed(hass, session)
    await pass_time(hass, freezer, 4)

    assert fake.open_count == 2
    assert seen == [status(False, "lost"), status(True)]
    await pass_time(hass, freezer, 20)
    assert fake.open_count == 2
    await session.async_close()


async def test_close_while_waiting_to_reopen(hass, freezer):
    fake, session = make(hass)
    seen, _ = await subscribed(hass, session)
    fake.drop()
    await hass.async_block_till_done()

    await session.async_close()
    told = len(seen)
    await pass_time(hass, freezer, 20)

    assert fake.open_count == 1
    assert len(seen) == told


async def test_read_error_counts_as_loss(hass, freezer, caplog):
    fake, session = make(hass)
    seen, _ = await subscribed(hass, session)

    fake.fail_read(OSError("cable gone"))
    await hass.async_block_till_done()
    assert seen[-1] == status(False, "lost")
    assert fake.closed is True
    assert f"Lost {URL}: cable gone" in caplog.text

    await pass_time(hass, freezer, 6)
    assert fake.open_count == 2
    assert seen[-1] == status(True)
    await session.async_close()


async def test_wait_connected_times_out(hass, freezer):
    fake, session = make(hass)
    fake.fail_open = OSError("busy")
    await subscribed(hass, session)
    waiting = asyncio.create_task(session.async_wait_connected(10))
    await asyncio.sleep(0)

    await pass_time(hass, freezer, 11)

    with pytest.raises(PortError) as err:
        await waiting
    assert err.value.code == "not_open"
    await session.async_close()
