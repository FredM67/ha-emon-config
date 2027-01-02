"""The WebSocket commands and the service that reach a device's serial port."""
import asyncio
from unittest.mock import patch

import pytest
import voluptuous as vol
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from homeassistant.components.usb.models import SerialDevice
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component

from custom_components.emontx_config.const import DOMAIN
from custom_components.emontx_config.port import PortError, PortManager

from .fake_port import FakePort

SCAN = "custom_components.emontx_config.devices.usb.async_scan_serial_ports"


def status(connected: bool, reason: str | None = None) -> dict:
    return {"type": "status", "connected": connected, "reason": reason}


@pytest.fixture
def fake() -> FakePort:
    return FakePort()


@pytest.fixture
def ports(hass: HomeAssistant):
    """Serial ports Home Assistant reports: one ready device, "emontx"."""
    esphome = MockConfigEntry(domain="esphome", data={"device_name": "emontx"})
    esphome.add_to_hass(hass)
    found = [
        SerialDevice(
            device=f"esphome-hass://esphome/{esphome.entry_id}?port_name=emontx",
            serial_number=None,
            manufacturer=None,
            description=None,
        )
    ]
    with patch(SCAN, side_effect=lambda hass: list(found)):
        yield found


@pytest.fixture
async def entry(hass: HomeAssistant, fake: FakePort, ports):
    """The integration set up with the fake port behind its port manager."""
    with patch(
        "custom_components.emontx_config._async_register_panel", return_value=None
    ), patch("homeassistant.components.frontend.async_remove_panel"):
        assert await async_setup_component(hass, DOMAIN, {})
        manager = PortManager(hass, open_port=fake.open)
        hass.data[DOMAIN]["ports"] = manager
        await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        await hass.async_block_till_done()
        assert hass.data[DOMAIN]["ports"] is manager
        yield hass.config_entries.async_entries(DOMAIN)[0]
        await manager.async_close()


async def pass_time(hass: HomeAssistant, freezer, seconds: float) -> None:
    freezer.tick(seconds)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def call(client, type_: str, **fields) -> dict:
    """Send a command and return its result message."""
    await client.send_json_auto_id({"type": f"emontx_config/{type_}", **fields})
    return await client.receive_json()


async def subscribe(client, device: str = "emontx") -> int:
    """Subscribe to an unopened port, read up to "connected", return the id."""
    result = await call(client, "subscribe_port", device=device)
    assert result["success"] and result["result"] is None
    events = [await client.receive_json()]
    if not events[0]["event"]["connected"]:
        events.append(await client.receive_json())
    assert events[-1]["event"] == status(True)
    assert {event["id"] for event in events} == {result["id"]}
    return result["id"]


async def test_list_devices_command(hass, hass_ws_client, entry, ports):
    client = await hass_ws_client(hass)

    result = await call(client, "list_devices")

    assert result["success"]
    [device] = result["result"]["devices"]
    assert device == {
        "name": "emontx",
        "state": "ready",
        "entry_id": ports[0].device.split("/")[-1].split("?")[0],
        "url": ports[0].device,
        "update_entity_id": None,
    }


async def test_subscribe_relays_status_and_lines(
    hass, hass_ws_client, entry, fake
):
    client = await hass_ws_client(hass)

    await client.send_json_auto_id(
        {"type": "emontx_config/subscribe_port", "device": "emontx"}
    )
    result = await client.receive_json()
    assert result["success"] and result["result"] is None
    assert (await client.receive_json())["event"] == status(False)
    assert (await client.receive_json())["event"] == status(True)

    fake.feed(b"hello\r\n")
    message = await client.receive_json()
    assert message["id"] == result["id"]
    assert message["event"] == {"type": "line", "line": "hello"}

    fake.drop()
    assert (await client.receive_json())["event"] == status(False, "lost")


async def test_subscribe_unknown_device(hass, hass_ws_client, entry, fake):
    client = await hass_ws_client(hass)

    result = await call(client, "subscribe_port", device="nobody")

    assert not result["success"]
    assert result["error"]["code"] == "not_found"
    assert fake.open_count == 0


async def test_subscribe_device_that_is_not_ready(
    hass, hass_ws_client, entry, fake, ports
):
    client = await hass_ws_client(hass)
    await call(client, "list_devices")
    ports.clear()

    result = await call(client, "subscribe_port", device="emontx")

    assert result["error"]["code"] == "not_found"
    assert fake.open_count == 0


def add_update_entity(hass: HomeAssistant, ports) -> str:
    """Give the ready device the firmware update entity of the package."""
    entry_id = ports[0].device.split("/")[-1].split("?")[0]
    return (
        er.async_get(hass)
        .async_get_or_create(
            "update",
            "esphome",
            "AA:BB:CC:DD:EE:FF/update/emonTx firmware",
            config_entry=hass.config_entries.async_get_entry(entry_id),
        )
        .entity_id
    )


def set_update_state(
    hass: HomeAssistant,
    entity_id: str,
    in_progress: bool,
    percentage: float | None = None,
    version: str = "v1.2.1",
    **attributes,
) -> None:
    hass.states.async_set(
        entity_id,
        "on",
        {
            "in_progress": in_progress,
            "update_percentage": percentage,
            "installed_version": version,
            **attributes,
        },
    )


def update(in_progress: bool, percentage: int | None, version: str = "v1.2.1") -> dict:
    return {
        "type": "update",
        "in_progress": in_progress,
        "percentage": percentage,
        "installed_version": version,
    }


async def next_event(client) -> dict:
    return (await client.receive_json(timeout=5))["event"]


async def test_subscription_relays_update_entity(
    hass, hass_ws_client, entry, fake, ports
):
    entity_id = add_update_entity(hass, ports)
    set_update_state(hass, entity_id, False)
    client = await hass_ws_client(hass)
    watchers = hass.bus.async_listeners().get("state_changed", 0)

    result = await call(client, "subscribe_port", device="emontx")

    assert result["success"]
    events = [await next_event(client) for _ in range(3)]
    # The state comes with the subscription, whether the port is open yet or not
    assert events.count(update(False, None)) == 1
    assert [e for e in events if e["type"] == "status"] == [status(False), status(True)]

    set_update_state(hass, entity_id, True, 40.0)
    assert await next_event(client) == update(True, 40)
    # Another attribute changed, none of the three: nothing is sent
    set_update_state(hass, entity_id, True, 40.0, title="emonTx")
    set_update_state(hass, entity_id, False, version="v1.3.0")
    assert await next_event(client) == update(False, None, "v1.3.0")
    # The device is gone: the entity keeps none of the attributes
    hass.states.async_set(entity_id, "unavailable")
    assert await next_event(client) == {**update(False, None), "installed_version": None}

    await client.send_json_auto_id(
        {"type": "unsubscribe_events", "subscription": result["id"]}
    )
    assert (await client.receive_json())["success"]
    assert hass.bus.async_listeners().get("state_changed", 0) == watchers
    set_update_state(hass, entity_id, True, 10)
    await hass.async_block_till_done()
    # The next message is the answer to this request, not an update
    assert (await call(client, "list_devices"))["type"] == "result"


async def test_update_entity_without_state_sends_nothing_yet(
    hass, hass_ws_client, entry, fake, ports
):
    entity_id = add_update_entity(hass, ports)
    client = await hass_ws_client(hass)

    await subscribe(client)
    set_update_state(hass, entity_id, True)

    assert await next_event(client) == update(True, None)


async def test_no_update_messages_without_entity(hass, hass_ws_client, entry, fake):
    hass.states.async_set("update.x", "on", {"in_progress": True})
    client = await hass_ws_client(hass)

    await subscribe(client)
    hass.states.async_set("update.x", "on", {"in_progress": False})
    await hass.async_block_till_done()
    fake.feed(b"hello\r\n")

    assert await next_event(client) == {"type": "line", "line": "hello"}


async def test_send_command_needs_subscription(hass, hass_ws_client, entry, fake):
    client = await hass_ws_client(hass)
    other = await hass_ws_client(hass)
    await subscribe(other)

    result = await call(client, "send_command", device="emontx", command="l")

    assert not result["success"]
    assert result["error"]["code"] == "not_open"
    assert fake.written == []


async def test_send_command_writes(hass, hass_ws_client, entry, fake):
    client = await hass_ws_client(hass)
    await subscribe(client)

    result = await call(client, "send_command", device="emontx", command="l")

    assert result["success"] and result["result"] is None
    assert fake.written == [b"l\n"]

    result = await call(client, "send_command", device="emontx", command="x" * 64)
    assert result["error"]["code"] == "invalid_command"
    result = await call(client, "send_command", device="nobody", command="l")
    assert result["error"]["code"] == "not_open"
    assert fake.written == [b"l\n"]


async def test_two_clients_confirmation_guard(hass, hass_ws_client, entry, fake):
    first = await hass_ws_client(hass)
    second = await hass_ws_client(hass)
    await subscribe(first)
    result = await call(second, "subscribe_port", device="emontx")
    assert (await second.receive_json())["event"] == status(True)
    assert fake.open_count == 1

    assert (await call(first, "send_command", device="emontx", command="z"))[
        "success"
    ]
    result = await call(second, "send_command", device="emontx", command="y")

    assert result["error"]["code"] == "confirmation_refused"
    assert fake.written == [b"z\n"]


async def test_unsubscribe_releases_only_its_own_subscription(
    hass, hass_ws_client, entry, fake, freezer
):
    client = await hass_ws_client(hass)
    first = await subscribe(client)
    second = (await call(client, "subscribe_port", device="emontx"))["id"]
    assert (await client.receive_json())["event"] == status(True)

    await client.send_json_auto_id(
        {"type": "unsubscribe_events", "subscription": first}
    )
    assert (await client.receive_json())["success"]
    await client.send_json_auto_id(
        {"type": "unsubscribe_events", "subscription": first}
    )
    assert (await client.receive_json())["error"]["code"] == "not_found"

    await pass_time(hass, freezer, 11)
    assert fake.closed is False
    assert (await call(client, "send_command", device="emontx", command="l"))[
        "success"
    ]
    fake.feed(b"still here\r\n")
    assert (await client.receive_json())["id"] == second

    await client.send_json_auto_id(
        {"type": "unsubscribe_events", "subscription": second}
    )
    assert (await client.receive_json())["success"]
    result = await call(client, "send_command", device="emontx", command="l")
    assert result["error"]["code"] == "not_open"
    await pass_time(hass, freezer, 11)
    assert fake.closed is True


async def test_closing_the_client_releases_the_port(
    hass, hass_ws_client, entry, fake, freezer
):
    client = await hass_ws_client(hass)
    await subscribe(client)

    await client.close()
    await hass.async_block_till_done()
    assert fake.closed is False
    await pass_time(hass, freezer, 11)

    assert fake.closed is True


@pytest.mark.parametrize("leave", ["close", "unsubscribe"])
async def test_leaving_while_subscribing_does_not_hold_the_port(
    hass, hass_ws_client, entry, fake, ports, leave
):
    client = await hass_ws_client(hass)
    scanning, gate = asyncio.Event(), asyncio.Event()

    async def slow_scan(hass):
        scanning.set()
        await gate.wait()
        return list(ports)

    with patch(SCAN, side_effect=slow_scan):
        await client.send_json(
            {"id": 1, "type": "emontx_config/subscribe_port", "device": "emontx"}
        )
        await scanning.wait()
        if leave == "close":
            await client.close()
        else:
            await client.send_json(
                {"id": 2, "type": "unsubscribe_events", "subscription": 1}
            )
            assert (await client.receive_json())["success"]
        # Let the server notice before the scan ends
        await asyncio.sleep(0.05)
        gate.set()
        await hass.async_block_till_done(wait_background_tasks=False)
        await asyncio.sleep(0.05)

    assert fake.open_count == 0


async def test_unload_closes_the_port_under_open_subscriptions(
    hass, hass_ws_client, entry, fake
):
    client = await hass_ws_client(hass)
    await subscribe(client)

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert fake.closed is True
    assert (await client.receive_json())["event"] == status(False, "closed")
    result = await call(client, "send_command", device="emontx", command="l")
    assert result["error"]["code"] == "not_open"
    result = await call(client, "subscribe_port", device="emontx")
    assert result["error"]["code"] == "not_found"
    assert fake.open_count == 1
    assert "ports" not in hass.data[DOMAIN]
    assert not hass.services.has_service(DOMAIN, "send_command")


@pytest.mark.parametrize(
    "command",
    [
        {"type": "emontx_config/list_devices"},
        {"type": "emontx_config/subscribe_port", "device": "emontx"},
        {"type": "emontx_config/send_command", "device": "emontx", "command": "l"},
    ],
)
async def test_commands_require_admin(
    hass, hass_ws_client, hass_admin_user, entry, fake, command
):
    hass_admin_user.groups = []
    client = await hass_ws_client(hass)

    await client.send_json_auto_id(command)
    result = await client.receive_json()

    assert result["error"]["code"] == "unauthorized"
    assert fake.open_count == 0


async def send_service(hass: HomeAssistant, command: str, device="emontx") -> None:
    await hass.services.async_call(
        DOMAIN,
        "send_command",
        {"device": device, "command": command},
        blocking=True,
    )


async def test_service_opens_sends_and_releases(hass, entry, fake, freezer):
    await send_service(hass, "s")

    assert fake.open_count == 1
    assert fake.written == [b"s\n"]
    assert fake.closed is False
    await pass_time(hass, freezer, 11)
    assert fake.closed is True


async def test_service_rejects_long_command(hass, entry, fake):
    with pytest.raises(vol.Invalid):
        await send_service(hass, "x" * 64)
    assert fake.open_count == 0

    await send_service(hass, "x" * 63)
    assert fake.written == [b"x" * 63 + b"\n"]


@pytest.mark.parametrize(
    "command", ["", "   ", "x" * 64, "caf\u00e9", "a\nb", "\t"]
)
async def test_service_refuses_unsendable_command_without_opening(
    hass, entry, fake, command
):
    with pytest.raises(vol.Invalid):
        await send_service(hass, command)
    assert fake.open_count == 0


async def test_service_device_not_ready(hass, entry, fake):
    with pytest.raises(ServiceValidationError):
        await send_service(hass, "l", device="nobody")
    assert fake.open_count == 0


async def test_service_port_does_not_open(hass, entry, fake, freezer):
    fake.fail_open = OSError("busy")
    task = asyncio.create_task(send_service(hass, "l"))
    while not fake.open_count:
        await asyncio.sleep(0)

    freezer.tick(11)
    async_fire_time_changed(hass)

    with pytest.raises(PortError) as err:
        await task
    assert err.value.code == "not_open"
    # Its subscription is gone: nothing tries to open the port again
    tried = fake.open_count
    for _ in range(3):
        await pass_time(hass, freezer, 6)
    assert fake.open_count == tried


async def test_old_repair_issue_is_removed(hass):
    """The repair issue a 1.x version left behind is removed at setup."""
    registry = ir.async_get(hass)
    ir.async_create_issue(
        hass,
        DOMAIN,
        "v2_migration",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="v2_migration",
    )
    with patch(
        "custom_components.emontx_config._async_register_panel", return_value=None
    ):
        assert await async_setup_component(hass, DOMAIN, {})
        await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        await hass.async_block_till_done()

    assert registry.async_get_issue(DOMAIN, "v2_migration") is None
