"""Base commune des entités Jour Tempo."""

from __future__ import annotations

from collections.abc import Iterable

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTRIBUTION, DOMAIN, NAME, URL_DOC
from .coordinator import JourTempoConfigEntry, JourTempoCoordinator
from .tarif import SANS_CONTRAT


def retirer_absentes(
    hass: HomeAssistant, entry: JourTempoConfigEntry, plateforme: str, entites: Iterable[JourTempoEntity]
) -> None:
    """Contrat changé : les capteurs qui n'ont plus lieu d'être quittent le registre."""
    registre = er.async_get(hass)
    gardees = {e.unique_id for e in entites}
    for ancienne in er.async_entries_for_config_entry(registre, entry.entry_id):
        if ancienne.domain == plateforme and ancienne.unique_id not in gardees:
            registre.async_remove(ancienne.entity_id)


class JourTempoEntity(CoordinatorEntity[JourTempoCoordinator]):
    """Entité rattachée à l'appareil « Jour Tempo »."""

    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION
    _plateforme: str  # "sensor" ou "binary_sensor"

    def __init__(self, coordinator: JourTempoCoordinator, cle: str, option: str | None = None) -> None:
        """`option` : « tempo » ou « ejp » si l'entité ne sert qu'à ce contrat ; masquée au départ chez les autres."""
        super().__init__(coordinator)
        if option is not None and coordinator.contrat.option not in (SANS_CONTRAT, option):
            self._attr_entity_registry_enabled_default = False
        self._attr_translation_key = cle
        self._attr_unique_id = f"{DOMAIN}_{cle}"
        # Identifiant stable, quelle que soit la langue de Home Assistant.
        self.entity_id = f"{self._plateforme}.{DOMAIN}_{cle}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, DOMAIN)},
            name=NAME,
            manufacturer=NAME,
            model="API v1",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=URL_DOC,
        )
