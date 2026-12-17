"""Lecture de l'API Jour Tempo (tempo.json, ejp.json, pp.json, tarifs.json)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CONTRAT,
    CONF_PLAGES,
    CONF_PLAGES_ETE,
    CONF_PRIX_BASE,
    CONF_PRIX_HC,
    CONF_PRIX_HP,
    CONF_PUISSANCE,
    COULEURS,
    DEBUT_JOUR,
    DOMAIN,
    REQUEST_TIMEOUT,
    SCAN_INTERVAL,
    TARIFS_INTERVAL,
    URL_EJP,
    URL_PP,
    URL_TARIFS,
    URL_TEMPO,
    USER_AGENT,
)
from .tarif import SANS_CONTRAT, Contrat, heures_creuses, lire_plages, periode, prochaine_bascule

_LOGGER = logging.getLogger(__name__)

type JourTempoConfigEntry = ConfigEntry[JourTempoCoordinator]


class JourTempoErreur(Exception):
    """L'API n'a pas répondu correctement."""


@dataclass
class JourTempoDonnees:
    """Dernières réponses valides de l'API."""

    tempo: dict[str, Any] | None = None
    ejp: dict[str, Any] | None = None
    pp: dict[str, Any] | None = None
    tarifs: dict[str, Any] | None = None


def lire_contrat(options: Mapping[str, Any]) -> Contrat:
    """Contrat choisi dans la configuration."""
    prix = {"base": CONF_PRIX_BASE, "hp": CONF_PRIX_HP, "hc": CONF_PRIX_HC}
    option = options.get(CONF_CONTRAT, SANS_CONTRAT)
    noms = {"base": ("base",), "hc": ("hp", "hc")}.get(option, ())
    return Contrat(
        option=option,
        puissance=int(options.get(CONF_PUISSANCE, 6)),
        plages=lire_plages(options.get(CONF_PLAGES)) if option == "hc" else (),
        plages_ete=lire_plages(options.get(CONF_PLAGES_ETE)) if option == "hc" else (),
        prix={nom: float(options[prix[nom]]) for nom in noms if options.get(prix[nom])},
    )


async def lire_json(session: aiohttp.ClientSession, url: str) -> dict[str, Any]:
    """Télécharge un fichier JSON de l'API."""
    try:
        async with asyncio.timeout(REQUEST_TIMEOUT):
            reponse = await session.get(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            reponse.raise_for_status()
            donnees = await reponse.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        raise JourTempoErreur(f"{url} : {err}") from err
    if not isinstance(donnees, dict) or donnees.get("api") != "v1":
        raise JourTempoErreur(f"{url} : réponse inattendue")
    return donnees


def est_perime(fichier: dict[str, Any] | None) -> bool:
    """Vrai si le fichier manque ou si sa date `perime_apres` est dépassée."""
    if not fichier:
        return True
    limite = fichier.get("perime_apres")
    if not isinstance(limite, str) or not limite:
        return True  # absente ou mal typée (un nombre, une liste…) : la donnée n'est plus garantie
    try:
        quand = datetime.fromisoformat(limite)
    except ValueError:
        return True
    if quand.tzinfo is None:
        quand = quand.replace(tzinfo=dt_util.get_default_time_zone())
    return dt_util.now() > quand


def jour_facture(nom: str, fuseau: tzinfo) -> date:
    """Jour en cours sur la facture, à l'heure de Paris : il commence à 6 h (Tempo) ou à 1 h (EJP).

    Le décalage se retire à l'heure affichée par l'horloge, pas au temps écoulé : juste aussi
    les nuits de changement d'heure.
    """
    horloge = dt_util.now(fuseau).replace(tzinfo=None)
    return (horloge - DEBUT_JOUR[nom]).date()


def bloc_du_jour(nom: str, fichier: dict[str, Any], jour: date) -> dict[str, Any]:
    """Couleur ou état EJP d'une date, au format des blocs `aujourdhui` et `demain` de l'API."""
    cle = jour.isoformat()
    for bloc in (fichier.get("aujourdhui"), fichier.get("demain")):
        if isinstance(bloc, dict) and bloc.get("date") == cle:
            return bloc
    # La veille, entre minuit et le début du jour facturé : l'API la garde dans son calendrier.
    if nom == "tempo":
        code = (fichier.get("calendrier") or {}).get(cle)
        return {"date": cle, "code": code, "libelle": (fichier.get("legende") or {}).get(code)}
    ejp = ((fichier.get("jours") or {}).get(cle) or {}).get("ejp")
    if isinstance(ejp, bool):
        return {"date": cle, "code": "ejp" if ejp else "normal", "libelle": "Jour EJP" if ejp else "Jour normal"}
    if 4 <= jour.month <= 10:  # nuit du 1er novembre, avant 1 h
        return {"date": cle, "code": "hors-saison", "libelle": "Hors saison"}
    return {"date": cle, "code": None, "libelle": None}


class JourTempoCoordinator(DataUpdateCoordinator[JourTempoDonnees]):
    """Interroge l'API toutes les 15 minutes (la grille de prix, toutes les 6 heures)."""

    config_entry: JourTempoConfigEntry

    def __init__(self, hass: HomeAssistant, entry: JourTempoConfigEntry, fuseau: tzinfo) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
        )
        self._session = async_get_clientsession(hass)
        self.fuseau = fuseau
        self.contrat = lire_contrat(entry.options)
        self._tarifs_lus: datetime | None = None
        self._dernier_etat: tuple | None = None

    # ---------- Ce que disent les fichiers, à une date donnée ----------

    def bloc(self, nom: str, jour: str) -> dict[str, Any] | None:
        """Bloc du jour facturé (`aujourdhui`) ou du suivant (`demain`) ; None si la donnée est périmée."""
        fichier: dict[str, Any] | None = getattr(self.data, nom, None)
        if est_perime(fichier):
            return None
        quand = jour_facture(nom, self.fuseau)
        if jour == "demain":
            quand += timedelta(days=1)
        return bloc_du_jour(nom, fichier, quand)

    def couleur(self, jour: date) -> str | None:
        """Couleur Tempo officielle d'une date."""
        if est_perime(self.data.tempo):
            return None
        code = bloc_du_jour("tempo", self.data.tempo, jour).get("code")
        return code if code in COULEURS else None

    def est_ejp(self, jour: date) -> bool | None:
        """Vrai si la date est un jour EJP, None si EDF ne l'a pas encore dit."""
        if est_perime(self.data.ejp):
            return None
        return {"ejp": True, "normal": False, "hors-saison": False}.get(
            bloc_du_jour("ejp", self.data.ejp, jour).get("code")
        )

    def est_pp(self, jour: date) -> bool | None:
        """Vrai si RTE a signalé un jour PP : depuis le 1er novembre 2026, c'est un jour rouge, connu jusqu'à deux jours avant."""
        if est_perime(self.data.pp):
            return None
        code = (self.data.pp.get("calendrier") or {}).get(jour.isoformat())
        return {"pp": True, "non-pp": False, "non-eligible": False, "hors-periode": False}.get(code)

    # ---------- Prix en cours ----------

    def horloge(self) -> datetime:
        """Heure affichée à Paris, sans fuseau."""
        return dt_util.now(self.fuseau).replace(tzinfo=None)

    def periode_a(self, quand: datetime) -> str | None:
        return periode(self.contrat, quand, self.couleur, self.est_ejp)

    def prochaine_bascule(self) -> datetime | None:
        """Prochain changement de prix, avec son fuseau."""
        quand = prochaine_bascule(self.contrat, self.horloge(), self.periode_a)
        return None if quand is None else quand.replace(tzinfo=self.fuseau)

    def _etat(self) -> tuple:
        """Ce qui, en changeant, doit faire republier les capteurs : jour facturé, période, validité des fichiers."""
        return (
            jour_facture("tempo", self.fuseau),
            jour_facture("ejp", self.fuseau),
            self.periode_a(self.horloge()),
            heures_creuses(self.contrat, self.horloge(), self.couleur, self.est_ejp),
            est_perime(self.data.tempo),
            est_perime(self.data.ejp),
            est_perime(self.data.pp),
        )

    def memoriser_etat(self) -> None:
        """Appelé après chaque publication des données : le contrôle de la minute repart de l'état publié."""
        self._dernier_etat = self._etat()

    def a_bascule(self) -> bool:
        """Vrai une seule fois, à la minute où le jour facturé, la période de prix ou une validité change."""
        etat = self._etat()
        change = etat != self._dernier_etat
        self._dernier_etat = etat
        return change

    # ---------- Lecture ----------

    async def _async_update_data(self) -> JourTempoDonnees:
        precedent = self.data or JourTempoDonnees()
        urls = {"tempo": URL_TEMPO, "ejp": URL_EJP, "pp": URL_PP}
        maintenant = dt_util.utcnow()
        if self.contrat.actif and (self._tarifs_lus is None or maintenant - self._tarifs_lus >= TARIFS_INTERVAL):
            urls["tarifs"] = URL_TARIFS
        reponses = dict(
            zip(urls, await asyncio.gather(*(lire_json(self._session, u) for u in urls.values()), return_exceptions=True))
        )
        for err in (r for r in reponses.values() if isinstance(r, Exception)):
            if not isinstance(err, JourTempoErreur):
                raise err
            _LOGGER.debug("Jour Tempo : %s", err)
        echecs = [reponses[n] for n in ("tempo", "ejp") if isinstance(reponses[n], Exception)]
        if len(echecs) == 2 and precedent.tempo is None and precedent.ejp is None:
            raise UpdateFailed(f"API Jour Tempo injoignable : {echecs[0]}")
        if isinstance(reponses.get("tarifs"), dict):
            self._tarifs_lus = maintenant
        # Un fichier en erreur garde sa dernière valeur ; `perime_apres` passe
        # ensuite les capteurs à « inconnu » si la panne dure.
        return JourTempoDonnees(
            **{
                nom: reponses[nom] if isinstance(reponses.get(nom), dict) else getattr(precedent, nom)
                for nom in ("tempo", "ejp", "pp", "tarifs")
            }
        )
