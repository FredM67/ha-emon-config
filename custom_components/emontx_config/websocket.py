"""The WebSocket commands that connect a panel to a device's serial port."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback

from .const import DOMAIN
from .devices import as_dict, async_list_devices
from .port import PortError, PortSession

# hass.data key of the panels' subscriptions:
# {(connection, subscription id): (device name, port session)}
_PANELS = "panels"


@callback
def async_register(hass: HomeAssistant) -> None:
    """Register the commands."""
    websocket_api.async_register_command(hass, websocket_list_devices)
    websocket_api.async_register_command(hass, websocket_subscribe_port)
    websocket_api.async_register_command(hass, websocket_send_command)


async def async_ready_session(hass: HomeAssistant, name: str) -> PortSession | None:
    """Return the port session of a device, None if the device is not ready."""
    if not (entries := hass.config_entries.async_entries(DOMAIN)):
        return None
    devices = await async_list_devices(hass, entries[0])
    url = next((device.url for device in devices if device.name == name), None)
    # Looked up after the scan: the integration may have been unloaded meanwhile,
    # and a session of a closed manager would never be closed
    manager = hass.data[DOMAIN].get("ports")
    if url is None or manager is None:
        return None
    return manager.async_session(url)


@websocket_api.websocket_command({vol.Required("type"): "emontx_config/list_devices"})
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_list_devices(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the devices the panel can talk to."""
    if not (entries := hass.config_entries.async_entries(DOMAIN)):
        connection.send_error(msg["id"], "not_found", "No config entry found")
        return

    devices = await async_list_devices(hass, entries[0])
    connection.send_result(msg["id"], {"devices": [as_dict(d) for d in devices]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "emontx_config/subscribe_port",
        vol.Required("device"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_subscribe_port(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Send the status and the lines of a device's port until unsubscribed."""
    panels = hass.data[DOMAIN].setdefault(_PANELS, {})
    key = (connection, msg["id"])
    unsubscribe: CALLBACK_TYPE | None = None
    released = False

    @callback
    def release() -> None:
        nonlocal released
        released = True
        panels.pop(key, None)
        if unsubscribe is not None:
            unsubscribe()

    # Registered before the first await: a panel that leaves while the devices are
    # listed must not subscribe afterwards, as nothing would ever release the port
    connection.subscriptions[msg["id"]] = release

    session = await async_ready_session(hass, msg["device"])
    if session is None:
        connection.subscriptions.pop(msg["id"], None)
        connection.send_error(
            msg["id"], "not_found", f"{msg['device']} has no serial port that is ready"
        )
        return

    connection.send_result(msg["id"])
    if released:
        return

    @callback
    def forward(message: dict[str, Any]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], message))

    unsubscribe = session.async_subscribe(connection, forward)
    panels[key] = (msg["device"], session)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "emontx_config/send_command",
        vol.Required("device"): str,
        vol.Required("command"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_send_command(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Write a command to the port of a device this connection is subscribed to."""
    panels = hass.data[DOMAIN].get(_PANELS, {})
    # The newest first: an older one may be of a port the device no longer has
    session = next(
        (
            session
            for (subscriber, _), (device, session) in reversed(panels.items())
            if subscriber is connection and device == msg["device"]
        ),
        None,
    )
    if session is None:
        connection.send_error(
            msg["id"], "not_open", f"Not subscribed to {msg['device']}"
        )
        return

    try:
        await session.async_send(connection, msg["command"])
    except PortError as err:
        connection.send_error(msg["id"], err.code, str(err))
        return
    connection.send_result(msg["id"])
