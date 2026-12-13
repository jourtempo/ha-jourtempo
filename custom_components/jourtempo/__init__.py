"""Jour Tempo : couleur Tempo et jour EJP depuis l'API gratuite de jourtempo.fr."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .const import FUSEAU
from .coordinator import JourTempoConfigEntry, JourTempoCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: JourTempoConfigEntry) -> bool:
    """Démarre l'intégration."""
    fuseau = await dt_util.async_get_time_zone(FUSEAU) or dt_util.get_default_time_zone()
    coordinator = JourTempoCoordinator(hass, entry, fuseau)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    @callback
    def _heure_pile(_quand) -> None:
        """Les capteurs basculent à 6 h (Tempo) et à 1 h (EJP) pile, sans attendre la lecture suivante."""
        coordinator.async_update_listeners()

    entry.async_on_unload(async_track_time_change(hass, _heure_pile, minute=0, second=0))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: JourTempoConfigEntry) -> bool:
    """Arrête l'intégration."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
