"""Jour Tempo : couleur Tempo, jours EJP et prix du kWh depuis l'API gratuite de jourtempo.fr."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .const import FUSEAU
from .coordinator import JourTempoConfigEntry, JourTempoCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.CALENDAR]


async def async_setup_entry(hass: HomeAssistant, entry: JourTempoConfigEntry) -> bool:
    """Démarre l'intégration."""
    fuseau = await dt_util.async_get_time_zone(FUSEAU) or dt_util.get_default_time_zone()
    coordinator = JourTempoCoordinator(hass, entry, fuseau)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    @callback
    def _chaque_minute(_quand) -> None:
        """Les capteurs basculent à l'heure pile, sans attendre la lecture suivante de l'API."""
        if coordinator.a_bascule():
            coordinator.async_update_listeners()

    entry.async_on_unload(async_track_time_change(hass, _chaque_minute, second=0))
    # Après chaque relève, l'état mémorisé est celui des données publiées : une échéance qui suit de près une relève
    # est vue à la minute suivante, sans notification en double.
    entry.async_on_unload(coordinator.async_add_listener(coordinator.memoriser_etat))
    entry.async_on_unload(entry.add_update_listener(_options_changees))
    return True


async def _options_changees(hass: HomeAssistant, entry: JourTempoConfigEntry) -> None:
    """Contrat modifié : on recrée les capteurs."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: JourTempoConfigEntry) -> bool:
    """Arrête l'intégration."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
