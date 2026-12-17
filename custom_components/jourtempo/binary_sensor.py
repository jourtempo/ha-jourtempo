"""Capteurs binaires : jours rouges à venir, heures creuses, heures au prix fort."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import JourTempoConfigEntry, jour_facture
from .entity import JourTempoEntity, retirer_absentes
from .tarif import PRIX_FORT, heures_creuses


async def async_setup_entry(
    hass: HomeAssistant, entry: JourTempoConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    entites: list[JourTempoEntity] = [
        JourTempoRouge(coordinator, "demain_rouge", 1),
        JourTempoRouge(coordinator, "apres_demain_rouge", 2),
    ]
    if coordinator.contrat.option in ("hc", "tempo"):
        entites.append(JourTempoHeuresCreuses(coordinator, "heures_creuses"))
    if coordinator.contrat.option in ("tempo", "ejp"):
        entites.append(JourTempoPrixFort(coordinator, "prix_fort"))
    retirer_absentes(hass, entry, "binary_sensor", entites)
    async_add_entities(entites)


class JourTempoRouge(JourTempoEntity, BinarySensorEntity):
    """Allumé quand un jour rouge est annoncé.

    La couleur officielle d'abord ; sinon le signal PP de RTE, publié dès l'avant-veille à midi : un jour PP est un
    jour rouge, un jour « non PP » ne l'est pas.
    """

    _plateforme = "binary_sensor"

    def __init__(self, coordinator, cle: str, decalage: int) -> None:
        super().__init__(coordinator, cle, "tempo")
        self._decalage = decalage

    def _jour(self) -> date:
        return jour_facture("tempo", self.coordinator.fuseau) + timedelta(days=self._decalage)

    @property
    def is_on(self) -> bool | None:
        couleur = self.coordinator.couleur(self._jour())
        if couleur is not None:
            return couleur == "rouge"
        return self.coordinator.est_pp(self._jour())

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        jour = self._jour()
        source = None
        if self.coordinator.couleur(jour) is not None:
            source = "couleur officielle"
        elif self.coordinator.est_pp(jour) is not None:
            source = "signal PP de RTE"
        return {"date": jour.isoformat(), "source": source}


class JourTempoHeuresCreuses(JourTempoEntity, BinarySensorEntity):
    """Allumé pendant les heures creuses du contrat."""

    _plateforme = "binary_sensor"

    @property
    def is_on(self) -> bool | None:
        coordinator = self.coordinator
        return heures_creuses(coordinator.contrat, coordinator.horloge(), coordinator.couleur, coordinator.est_ejp)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        bascule = self.coordinator.prochaine_bascule()
        return {"prochain_changement": bascule.isoformat() if bascule else None}


class JourTempoPrixFort(JourTempoEntity, BinarySensorEntity):
    """Allumé de 6 h à 22 h un jour rouge, ou de 7 h à 1 h un jour EJP."""

    _plateforme = "binary_sensor"

    @property
    def is_on(self) -> bool | None:
        periode = self.coordinator.periode_a(self.coordinator.horloge())
        return None if periode is None else periode in PRIX_FORT
