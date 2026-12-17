"""WebSocket commands, send_command service and reload behaviour."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import Unauthorized
from homeassistant.setup import async_setup_component

from custom_components.emontx_config.const import DOMAIN


@pytest.fixture
async def setup_entry(hass: HomeAssistant):
    """Set up the integration with one config entry, panel registration mocked."""
    with patch(
        "custom_components.emontx_config._async_register_panel",
        return_value=None,
    ):
        assert await async_setup_component(hass, DOMAIN, {})
        await hass.async_block_till_done()
        await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        await hass.async_block_till_done()
        yield hass.config_entries.async_entries(DOMAIN)[0]


async def test_channel_names_merge_per_device(hass, setup_entry, hass_ws_client):
    """Saving one device's names keeps the names of the other devices."""
    client = await hass_ws_client(hass)

    await client.send_json_auto_id({
        "type": "emontx_config/save_channel_names",
        "channel_names": {"dev_a": {"ct": {"1": "Heat pump"}}, "dev_b": {"ct": {"1": "Oven"}}},
    })
    assert (await client.receive_json())["success"]

    await client.send_json_auto_id({
        "type": "emontx_config/save_channel_names",
        "channel_names": {"dev_a": {"ct": {"1": "Heat pump 2"}}},
    })
    assert (await client.receive_json())["success"]

    await client.send_json_auto_id({"type": "emontx_config/get_channel_names"})
    result = (await client.receive_json())["result"]["channel_names"]
    assert result == {"dev_a": {"ct": {"1": "Heat pump 2"}}, "dev_b": {"ct": {"1": "Oven"}}}


async def test_channel_names_reject_bad_shape(hass, setup_entry, hass_ws_client):
    """Channel names must be {device: {group: {key: name}}} with string names."""
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({
        "type": "emontx_config/save_channel_names",
        "channel_names": {"dev_a": {"ct": {"1": {"nested": "too deep"}}}},
    })
    msg = await client.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "invalid_format"


@pytest.mark.parametrize(
    "command",
    [
        {"type": "emontx_config/get_channel_names"},
        {"type": "emontx_config/save_channel_names", "channel_names": {}},
        {"type": "emontx_config/get_firmware_settings"},
        {"type": "emontx_config/save_firmware_settings", "firmware_settings": {}},
    ],
)
async def test_websocket_commands_require_admin(
    hass, setup_entry, hass_ws_client, hass_read_only_access_token, command
):
    """A non-admin user cannot read or change the stored settings."""
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json_auto_id(command)
    msg = await client.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "unauthorized"


async def test_firmware_settings_validated(hass, setup_entry, hass_ws_client):
    """Known keys are type-checked, unknown keys are dropped."""
    client = await hass_ws_client(hass)

    await client.send_json_auto_id({
        "type": "emontx_config/save_firmware_settings",
        "firmware_settings": {"firmware_direct_url": 123},
    })
    assert not (await client.receive_json())["success"]

    await client.send_json_auto_id({
        "type": "emontx_config/save_firmware_settings",
        "firmware_settings": {
            "check_frequency": "daily",
            "last_check": 1765000000000,
            "firmware_repo": "openenergymonitor/emon32-fw",
            "firmware_direct_url": "",
            "update_available": False,
            "unexpected": "dropped",
        },
    })
    assert (await client.receive_json())["success"]
    stored = setup_entry.options["firmware_settings"]
    assert stored["check_frequency"] == "daily"
    assert "unexpected" not in stored


async def test_send_command_calls_esphome(hass, setup_entry):
    """A valid call is forwarded to esphome.<device>_send_command."""
    calls = []

    async def esphome_send(call):
        calls.append(call.data)

    hass.services.async_register("esphome", "emonwifi_send_command", esphome_send)
    await hass.services.async_call(
        DOMAIN, "send_command", {"device": "emonwifi", "command": "l"}, blocking=True
    )
    assert calls == [{"command": "l"}]


@pytest.mark.parametrize(
    "data",
    [
        {"device": "emonwifi"},                     # no command
        {"device": "emonwifi", "command": ""},      # empty command
        {"device": "Bad Name!", "command": "l"},    # not an ESPHome service name
    ],
)
async def test_send_command_schema(hass, setup_entry, data):
    """Invalid calls are refused before anything is sent."""
    import voluptuous as vol

    with pytest.raises(vol.Invalid):
        await hass.services.async_call(DOMAIN, "send_command", data, blocking=True)


async def test_send_command_admin_only(hass, setup_entry, hass_read_only_user):
    """A non-admin user cannot send raw serial commands."""
    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            DOMAIN,
            "send_command",
            {"device": "emonwifi", "command": "r"},
            blocking=True,
            context=Context(user_id=hass_read_only_user.id),
        )


async def test_static_path_registered_once_across_reload(hass: HomeAssistant):
    """Reloading the entry must not register /emontx_config_static again."""
    register_static = AsyncMock()
    # Set up the component first: setting up its http dependency replaces hass.http
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    fake_http = MagicMock(async_register_static_paths=register_static)
    with patch.object(hass, "http", fake_http), patch(
        "homeassistant.components.frontend.async_register_built_in_panel"
    ), patch("homeassistant.components.frontend.async_remove_panel"):
        await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        await hass.async_block_till_done()
        entry = hass.config_entries.async_entries(DOMAIN)[0]

        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()

    assert register_static.await_count == 1
