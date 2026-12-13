"""Capteurs Jour Tempo : couleurs, jours restants, EJP, prix du kWh."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import COULEURS, COULEURS_EN, EJP_ETATS
from .coordinator import JourTempoConfigEntry, JourTempoCoordinator, est_perime
from .entity import JourTempoEntity, retirer_absentes
from .tarif import PERIODES, abonnement, prix_kwh


def _couleur(bloc: dict[str, Any]) -> str | None:
    code = bloc.get("code")
    return code if code in COULEURS else None  # « inconnu » avant l'annonce de RTE


def _ejp(bloc: dict[str, Any]) -> str | None:
    code = str(bloc.get("code") or "").replace("-", "_")
    return code if code in EJP_ETATS else None


def _restants(couleur: str) -> Callable[[dict[str, Any]], int | None]:
    def lire(fichier: dict[str, Any]) -> int | None:
        compteur = ((fichier.get("saison") or {}).get("compteurs") or {}).get(couleur) or {}
        valeur = compteur.get("restants")
        return valeur if isinstance(valeur, int) else None

    return lire


def _attributs_compteur(couleur: str) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def lire(fichier: dict[str, Any]) -> dict[str, Any]:
        saison = fichier.get("saison") or {}
        compteur = (saison.get("compteurs") or {}).get(couleur) or {}
        return {"saison": saison.get("periode"), "quota": compteur.get("quota"), "tombes": compteur.get("tombes")}

    return lire


@dataclass(frozen=True, kw_only=True)
class JourTempoSensorDescription(SensorEntityDescription):
    """Où lire la valeur dans l'API."""

    fichier: str  # "tempo" ou "ejp"
    valeur: Callable[[dict[str, Any]], Any]  # reçoit le bloc du jour si `jour` est donné, sinon le fichier
    jour: str | None = None  # "aujourdhui" ou "demain", au sens de la facture
    attributs: Callable[[dict[str, Any]], dict[str, Any]] | None = None


CAPTEURS: tuple[JourTempoSensorDescription, ...] = (
    JourTempoSensorDescription(
        key="couleur_aujourdhui",
        translation_key="couleur_aujourdhui",
        device_class=SensorDeviceClass.ENUM,
        options=COULEURS,
        fichier="tempo",
        valeur=_couleur,
        jour="aujourdhui",
    ),
    JourTempoSensorDescription(
        key="couleur_demain",
        translation_key="couleur_demain",
        device_class=SensorDeviceClass.ENUM,
        options=COULEURS,
        fichier="tempo",
        valeur=_couleur,
        jour="demain",
    ),
    # Mêmes couleurs en anglais, pour les cartes de tableau de bord qui les attendent ainsi. Masquées au départ.
    *(
        JourTempoSensorDescription(
            key=cle,
            translation_key=cle,
            device_class=SensorDeviceClass.ENUM,
            options=list(COULEURS_EN.values()),
            entity_registry_enabled_default=False,
            fichier="tempo",
            valeur=lambda bloc: COULEURS_EN.get(_couleur(bloc)),
            jour=jour,
        )
        for cle, jour in (("color_today", "aujourdhui"), ("color_tomorrow", "demain"))
    ),
    *(
        JourTempoSensorDescription(
            key=f"jours_restants_{couleur}",
            translation_key=f"jours_restants_{couleur}",
            state_class=SensorStateClass.MEASUREMENT,
            fichier="tempo",
            valeur=_restants(couleur),
            attributs=_attributs_compteur(couleur),
        )
        for couleur in COULEURS
    ),
    JourTempoSensorDescription(
        key="ejp_aujourdhui",
        translation_key="ejp_aujourdhui",
        device_class=SensorDeviceClass.ENUM,
        options=EJP_ETATS,
        fichier="ejp",
        valeur=_ejp,
        jour="aujourdhui",
    ),
    JourTempoSensorDescription(
        key="ejp_demain",
        translation_key="ejp_demain",
        device_class=SensorDeviceClass.ENUM,
        options=EJP_ETATS,
        fichier="ejp",
        valeur=_ejp,
        jour="demain",
    ),
    JourTempoSensorDescription(
        key="ejp_jours_restants",
        translation_key="ejp_jours_restants",
        state_class=SensorStateClass.MEASUREMENT,
        fichier="ejp",
        valeur=_restants("ejp"),
        attributs=_attributs_compteur("ejp"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: JourTempoConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    entites: list[JourTempoEntity] = [JourTempoSensor(coordinator, description) for description in CAPTEURS]
    if coordinator.contrat.actif:
        entites += [JourTempoPrix(coordinator, "prix_kwh"), JourTempoAbonnement(coordinator, "abonnement")]
        if coordinator.contrat.option != "base":
            entites += [JourTempoPeriode(coordinator, "periode"), JourTempoBascule(coordinator, "prochain_changement")]
    retirer_absentes(hass, entry, "sensor", entites)
    async_add_entities(entites)


class JourTempoSensor(JourTempoEntity, SensorEntity):
    """Un capteur lu dans tempo.json ou ejp.json."""

    entity_description: JourTempoSensorDescription
    _plateforme = "sensor"

    def __init__(self, coordinator: JourTempoCoordinator, description: JourTempoSensorDescription) -> None:
        super().__init__(coordinator, description.key, description.fichier)
        self.entity_description = description

    def _fichier(self) -> dict[str, Any] | None:
        fichier = getattr(self.coordinator.data, self.entity_description.fichier, None)
        return None if est_perime(fichier) else fichier

    @property
    def native_value(self) -> Any:
        description = self.entity_description
        if description.jour is not None:
            source = self.coordinator.bloc(description.fichier, description.jour)
        else:
            source = self._fichier()
        return None if source is None else description.valeur(source)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        description = self.entity_description
        fichier = getattr(self.coordinator.data, description.fichier, None)
        if not fichier:
            return None
        if description.jour is not None:
            bloc = self.coordinator.bloc(description.fichier, description.jour) or {}
            return {"date": bloc.get("date"), "libelle": bloc.get("libelle"), "perime_apres": fichier.get("perime_apres")}
        return None if description.attributs is None else description.attributs(fichier)


class _Tarif(JourTempoEntity, SensorEntity):
    """Capteur qui dépend du contrat choisi."""

    _plateforme = "sensor"

    def _periode(self) -> str | None:
        return self.coordinator.periode_a(self.coordinator.horloge())


class JourTempoPrix(_Tarif):
    """Prix TTC du kWh en ce moment, utilisable tel quel dans le tableau de bord Énergie."""

    _attr_native_unit_of_measurement = "EUR/kWh"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 4

    @property
    def native_value(self) -> float | None:
        return prix_kwh(self.coordinator.contrat, self._periode(), self.coordinator.data.tarifs)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        coordinator = self.coordinator
        grille = coordinator.data.tarifs or {}
        bascule = coordinator.prochaine_bascule()
        suivant = None
        if bascule is not None:
            quand = bascule.replace(tzinfo=None)
            suivant = prix_kwh(coordinator.contrat, coordinator.periode_a(quand), coordinator.data.tarifs)
        return {
            "periode": self._periode(),
            "prochain_prix": suivant,
            "prochain_changement": bascule.isoformat() if bascule else None,
            "source": "prix saisi" if coordinator.contrat.prix else "Tarif Bleu d'EDF",
            "grille_du": None if coordinator.contrat.prix else grille.get("applicable_le"),
            # Vrai quand la date de révision est passée sans relecture : le prix peut avoir changé.
            "grille_a_verifier": False if coordinator.contrat.prix else grille.get("a_verifier"),
        }


class JourTempoAbonnement(_Tarif):
    """Abonnement TTC par mois, selon la puissance."""

    _attr_native_unit_of_measurement = "EUR"
    _attr_suggested_display_precision = 2

    @property
    def native_value(self) -> float | None:
        return abonnement(self.coordinator.contrat, self.coordinator.data.tarifs)


class JourTempoPeriode(_Tarif):
    """Période tarifaire en cours."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = PERIODES

    @property
    def native_value(self) -> str | None:
        return self._periode()


class JourTempoBascule(_Tarif):
    """Heure du prochain changement de prix."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self) -> datetime | None:
        return self.coordinator.prochaine_bascule()
