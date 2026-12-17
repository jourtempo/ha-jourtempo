"""Calendriers : jours blancs et rouges Tempo, jours EJP."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import COULEURS
from .coordinator import JourTempoConfigEntry, JourTempoCoordinator, est_perime, jour_facture
from .entity import JourTempoEntity, retirer_absentes


async def async_setup_entry(
    hass: HomeAssistant, entry: JourTempoConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    entites: list[JourTempoEntity] = []
    if coordinator.contrat.option != "ejp":
        entites.append(CalendrierTempo(coordinator, "tempo"))
    if coordinator.contrat.option in ("ejp", "aucun"):
        entites.append(CalendrierEjp(coordinator, "ejp"))
    retirer_absentes(hass, entry, "calendar", entites)
    async_add_entities(entites)


class _Calendrier(JourTempoEntity, CalendarEntity):
    """Un événement par jour qui compte, aux heures de la facture."""

    _plateforme = "calendar"

    def _evenements(self) -> list[CalendarEvent]:
        raise NotImplementedError

    def _evenement(self, jour: date, debut: int, duree: int, titre: str, detail: str) -> CalendarEvent:
        # Heures de l'horloge à Paris : la fin se calcule avant de poser le fuseau.
        depart = datetime.combine(jour, time(debut))
        fuseau = self.coordinator.fuseau
        return CalendarEvent(
            start=depart.replace(tzinfo=fuseau),
            end=(depart + timedelta(hours=duree)).replace(tzinfo=fuseau),
            summary=titre,
            description=detail,
        )

    @property
    def event(self) -> CalendarEvent | None:
        """Événement en cours, sinon le prochain."""
        maintenant = dt_util.now()
        return next((e for e in self._evenements() if e.end > maintenant), None)

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        return [e for e in self._evenements() if e.end > start_date and e.start < end_date]


class CalendrierTempo(_Calendrier):
    """Jours blancs et rouges de la saison, et jours rouges déjà signalés par RTE."""

    def __init__(self, coordinator: JourTempoCoordinator, cle: str) -> None:
        super().__init__(coordinator, cle)

    def _evenements(self) -> list[CalendarEvent]:
        donnees = self.coordinator.data
        couleurs = dict((donnees.tempo or {}).get("calendrier") or {})
        if not est_perime(donnees.tempo):
            # Couleur officielle annoncée dans un bloc daté alors que le calendrier dit encore « inconnu ».
            for nom in ("aujourdhui", "demain"):
                bloc = (donnees.tempo or {}).get(nom)
                jour = bloc.get("date") if isinstance(bloc, dict) else None
                if not isinstance(jour, str) or bloc.get("code") not in COULEURS or couleurs.get(jour) in COULEURS:
                    continue
                try:
                    date.fromisoformat(jour)  # un bloc sans date valable est ignoré
                except ValueError:
                    continue
                couleurs[jour] = bloc["code"]
        if est_perime(donnees.tempo):
            # Donnée périmée : seuls les jours déjà finis restent (un fait passé), aucun jour en cours ni à venir.
            fini = jour_facture("tempo", self.coordinator.fuseau).isoformat()
            couleurs = {j: c for j, c in couleurs.items() if j < fini}
        sortie = {
            date.fromisoformat(j): (f"Jour {c} Tempo", "Couleur officielle publiée par RTE, de 6 h à 6 h.")
            for j, c in couleurs.items()
            if c in ("blanc", "rouge")
        }
        if not est_perime(donnees.pp):
            for j, code in (donnees.pp.get("calendrier") or {}).items():
                if code == "pp" and couleurs.get(j) not in COULEURS:  # la couleur officielle passe avant
                    sortie[date.fromisoformat(j)] = (
                        "Jour rouge Tempo (signal RTE)",
                        "Jour PP signalé par RTE : ce sera un jour rouge. Couleur officielle la veille vers 10 h 30.",
                    )
        return [self._evenement(j, 6, 24, *sortie[j]) for j in sorted(sortie)]


class CalendrierEjp(_Calendrier):
    """Jours EJP de la saison."""

    def _evenements(self) -> list[CalendarEvent]:
        jours = (self.coordinator.data.ejp or {}).get("jours") or {}
        if est_perime(self.coordinator.data.ejp):
            fini = jour_facture("ejp", self.coordinator.fuseau).isoformat()
            jours = {j: v for j, v in jours.items() if j < fini}
        return [
            self._evenement(date.fromisoformat(j), 7, 18, "Jour EJP", "Prix de pointe de 7 h à 1 h, d'après EDF.")
            for j in sorted(jours)
            if (jours[j] or {}).get("ejp") is True
        ]
