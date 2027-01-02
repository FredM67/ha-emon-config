"""Test the emonPi/Tx Configuration integration setup."""
import pytest
from unittest.mock import patch, AsyncMock

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.config_entries import ConfigEntryState
from homeassistant.setup import async_setup_component

from custom_components.emontx_config.const import DOMAIN, ISSUE_V2_MIGRATION, MIGRATION_URL


@pytest.fixture
def mock_panel_registration():
    """Mock panel registration."""
    with patch(
        "custom_components.emontx_config._async_register_panel",
        return_value=None,
    ) as mock:
        yield mock


async def test_setup_entry(hass: HomeAssistant, mock_panel_registration):
    """Test setting up the integration."""
    # Setup the integration
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    # Create a config entry
    entry = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    await hass.async_block_till_done()

    # Check entry was created
    entries = hass.config_entries.async_entries(DOMAIN)
    assert len(entries) == 1
    assert entries[0].state == ConfigEntryState.LOADED


async def test_unload_entry(hass: HomeAssistant, mock_panel_registration):
    """Test unloading the integration."""
    with patch(
        "homeassistant.components.frontend.async_remove_panel"
    ) as mock_remove:
        # Setup
        assert await async_setup_component(hass, DOMAIN, {})
        await hass.async_block_till_done()

        # Create entry
        await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "user"}
        )
        await hass.async_block_till_done()

        entries = hass.config_entries.async_entries(DOMAIN)
        assert len(entries) == 1

        # Unload
        await hass.config_entries.async_unload(entries[0].entry_id)
        await hass.async_block_till_done()

        # Check panel was removed
        mock_remove.assert_called_once_with(hass, "emontx-config")


async def test_service_registration(hass: HomeAssistant, mock_panel_registration):
    """Test that send_command service is registered."""
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    await hass.async_block_till_done()

    # Check service is registered
    assert hass.services.has_service(DOMAIN, "send_command")


async def test_v2_migration_issue(hass: HomeAssistant, mock_panel_registration):
    """The repair issue about version 2.0 exists while the entry is loaded."""
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    await hass.async_block_till_done()

    registry = ir.async_get(hass)
    issue = registry.async_get_issue(DOMAIN, ISSUE_V2_MIGRATION)
    assert issue is not None
    assert issue.severity is ir.IssueSeverity.WARNING
    assert issue.is_fixable is False
    assert issue.translation_key == ISSUE_V2_MIGRATION
    assert issue.learn_more_url == MIGRATION_URL

    with patch("homeassistant.components.frontend.async_remove_panel"):
        entry = hass.config_entries.async_entries(DOMAIN)[0]
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()

    assert registry.async_get_issue(DOMAIN, ISSUE_V2_MIGRATION) is None
