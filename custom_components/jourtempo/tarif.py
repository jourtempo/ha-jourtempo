"""Période et prix du kWh en cours. Calcul pur, sans Home Assistant : testable seul.

Les heures sont celles de l'horloge à Paris, sans fuseau (« naïves ») : un contrat se lit sur l'horloge,
y compris les nuits de changement d'heure.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

SANS_CONTRAT = "aucun"
CONTRATS = [SANS_CONTRAT, "tempo", "hc", "base", "ejp"]
PUISSANCES = [3, 6, 9, 12, 15, 18, 24, 30, 36]
PERIODES = [
    "base", "hp", "hc",
    "bleu_hp", "bleu_hc", "blanc_hp", "blanc_hc", "rouge_hp", "rouge_hc",
    "ejp_normal", "ejp_pointe",
]  # fmt: skip
# Les heures où l'on évite de consommer.
PRIX_FORT = {"rouge_hp", "ejp_pointe"}

Plage = tuple[int, int]  # minutes depuis minuit, début et fin ; une fin avant le début passe minuit


class PlagesInvalides(ValueError):
    """Les heures creuses saisies ne se lisent pas."""


def lire_plages(texte: str | None) -> tuple[Plage, ...]:
    """« 22:30-6:30 », « 22h30 - 6h30 ; 12h-14h », « 1h-7h et 12h30-14h30 » : plages en minutes."""
    plages: list[Plage] = []
    for morceau in re.split(r"[,;/\n]|\bet\b|\band\b", (texte or "").strip().lower()):
        morceau = morceau.strip()
        if not morceau:
            continue
        heure = r"(\d{1,2})\s*(?:[:h]\s*(\d{2})?)?"
        m = re.fullmatch(rf"(?:de\s+)?{heure}\s*(?:-|–|à|a|to)\s*{heure}", morceau)
        if not m:
            raise PlagesInvalides(morceau)
        h1, m1, h2, m2 = (int(x or 0) for x in m.groups())
        if h1 > 24 or h2 > 24 or m1 > 59 or m2 > 59:
            raise PlagesInvalides(morceau)
        debut, fin = (h1 * 60 + m1) % 1440, (h2 * 60 + m2) % 1440
        if debut == fin:
            raise PlagesInvalides(morceau)
        plages.append((debut, fin))
    minutes = [0] * 1440
    for debut, fin in plages:
        for i in range((fin - debut) % 1440):
            minutes[(debut + i) % 1440] += 1
    if max(minutes) > 1:
        raise PlagesInvalides("plages qui se chevauchent")
    return tuple(plages)


@dataclass(frozen=True)
class Contrat:
    """Ce que le foyer a choisi dans la configuration."""

    option: str = SANS_CONTRAT
    puissance: int = 6
    plages: tuple[Plage, ...] = ()
    plages_ete: tuple[Plage, ...] = ()  # réforme des heures creuses : autres heures d'avril à octobre
    prix: dict[str, float] = field(default_factory=dict)  # prix de la facture, s'il remplace la grille : base, hp, hc

    @property
    def actif(self) -> bool:
        return self.option != SANS_CONTRAT


def _dans(plages: tuple[Plage, ...], minute: int) -> bool:
    return any((minute - debut) % 1440 < (fin - debut) % 1440 for debut, fin in plages)


def _plages_du(contrat: Contrat, quand: datetime) -> tuple[Plage, ...]:
    if contrat.plages_ete and 4 <= quand.month <= 10:
        return contrat.plages_ete
    return contrat.plages


def periode(
    contrat: Contrat,
    quand: datetime,
    couleur: Callable[[date], str | None],
    ejp: Callable[[date], bool | None],
) -> str | None:
    """Période tarifaire à cet instant, ou None si la couleur ou le jour EJP n'est pas connu."""
    if contrat.option == "base":
        return "base"
    if contrat.option == "hc":
        return "hc" if _dans(_plages_du(contrat, quand), quand.hour * 60 + quand.minute) else "hp"
    if contrat.option == "tempo":
        code = couleur((quand - timedelta(hours=6)).date())
        return None if code is None else f"{code}_{'hp' if 6 <= quand.hour < 22 else 'hc'}"
    if contrat.option == "ejp":
        if 1 <= quand.hour < 7:
            return "ejp_normal"  # jamais de pointe à ces heures-là
        jour = ejp((quand - timedelta(hours=1)).date())
        return None if jour is None else "ejp_pointe" if jour else "ejp_normal"
    return None


def heures_creuses(
    contrat: Contrat,
    quand: datetime,
    couleur: Callable[[date], str | None],
    ejp: Callable[[date], bool | None],
) -> bool | None:
    """Vrai pendant les heures creuses du contrat. En Tempo, de 22 h à 6 h, que la couleur du jour soit connue ou non :
    un chauffe-eau doit pouvoir s'arrêter à 6 h même si RTE n'a pas encore publié la couleur."""
    if contrat.option == "tempo":
        return not 6 <= quand.hour < 22
    nom = periode(contrat, quand, couleur, ejp)
    return None if nom is None else nom.endswith("hc")


def prix_kwh(contrat: Contrat, nom: str | None, grille: dict[str, Any] | None) -> float | None:
    """Prix TTC du kWh en euros pour une période ; le prix saisi par le foyer passe avant la grille."""
    if nom is None:
        return None
    if contrat.option in ("base", "hc") and contrat.prix.get(nom) is not None:
        return contrat.prix[nom]
    kwh = (((grille or {}).get("options") or {}).get(contrat.option) or {}).get("kwh") or {}
    if contrat.option == "base":
        valeur = kwh.get(str(contrat.puissance))
    elif contrat.option == "hc":
        valeur = kwh.get(nom)
    elif contrat.option == "tempo":
        teinte, _, creuse = nom.partition("_")
        valeur = (kwh.get(teinte) or {}).get(creuse)
    else:
        valeur = kwh.get(nom.removeprefix("ejp_"))
    return valeur if isinstance(valeur, (int, float)) else None


def abonnement(contrat: Contrat, grille: dict[str, Any] | None) -> float | None:
    """Abonnement TTC en euros par mois. Inconnu pour une offre de marché : la grille ne la contient pas."""
    if contrat.prix:
        return None
    option = ((grille or {}).get("options") or {}).get(contrat.option) or {}
    valeur = (option.get("abonnement") or {}).get(str(contrat.puissance))
    return valeur if isinstance(valeur, (int, float)) else None


def prochaine_bascule(contrat: Contrat, quand: datetime, nom_a: Callable[[datetime], str | None]) -> datetime | None:
    """Prochain changement de période, sur deux jours ; None en option Base."""
    if contrat.option == "base" or not contrat.actif:
        return None
    bornes = {
        "tempo": (360, 1320),
        "ejp": (60, 420),
        "hc": tuple({m for p in (*contrat.plages, *contrat.plages_ete) for m in p} | {0}),
    }[contrat.option]
    actuelle = nom_a(quand)
    minuit = datetime.combine(quand.date(), time())
    for borne in sorted(minuit + timedelta(days=j, minutes=m) for j in range(3) for m in bornes):
        if borne <= quand:
            continue
        nom = nom_a(borne)
        if nom is None and contrat.option == "ejp":
            return None  # jour pas encore annoncé : rien ne dit que le prix changera
        if nom != actuelle:
            return borne
    return None
