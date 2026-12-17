"""Période et prix : calcul pur, sans Home Assistant."""

from datetime import date, datetime

import pytest

from custom_components.jourtempo.tarif import (
    Contrat,
    PlagesInvalides,
    abonnement,
    heures_creuses,
    lire_plages,
    periode,
    prix_kwh,
    prochaine_bascule,
)

# Grille du 1er août 2026, telle que publiée par https://jourtempo.fr/api/v1/tarifs.json
GRILLE = {"options": {
    "base": {"abonnement": {"6": 15.86, "9": 19.88}, "kwh": {"6": 0.2001, "9": 0.1985}},
    "hc": {"abonnement": {"6": 15.86}, "kwh": {"hp": 0.2142, "hc": 0.1589}},
    "tempo": {"abonnement": {"9": 19.7}, "kwh": {"bleu": {"hc": 0.1356, "hp": 0.1654},
                                                "blanc": {"hc": 0.1536, "hp": 0.1921},
                                                "rouge": {"hc": 0.1615, "hp": 0.7295}}},
    "ejp": {"abonnement": {"9": 19.52}, "kwh": {"normal": 0.1789, "pointe": 0.4324}},
}}
COULEURS = {date(2026, 12, 6): "bleu", date(2026, 12, 7): "rouge", date(2026, 12, 8): "rouge", date(2026, 12, 9): "blanc"}
EJP = {date(2026, 12, 7): True, date(2026, 12, 8): False}


def a(texte: str) -> datetime:
    return datetime.fromisoformat(texte)


def nom(contrat: Contrat, quand: str) -> str | None:
    return periode(contrat, a(quand), COULEURS.get, EJP.get)


@pytest.mark.parametrize(("texte", "attendu"), [
    ("22:30-6:30", ((1350, 390),)),
    ("22h30 - 6h30", ((1350, 390),)),
    ("de 22h à 6h", ((1320, 360),)),
    ("1h-7h et 12h30-14h30", ((60, 420), (750, 870))),
    ("01:30-07:30, 12:30-14:30", ((90, 450), (750, 870))),
    ("23h-24h;0h-7h", ((1380, 0), (0, 420))),
    ("", ()), (None, ()),
])
def test_lire_plages(texte, attendu):
    assert lire_plages(texte) == attendu


@pytest.mark.parametrize("texte", ["22-", "nuit", "25h-6h", "22:75-6:00", "6h-6h", "22h-6h, 5h-7h"])
def test_plages_refusees(texte):
    with pytest.raises(PlagesInvalides):
        lire_plages(texte)


@pytest.mark.parametrize(("quand", "attendu", "prix"), [
    ("2026-12-07T05:59", "bleu_hc", 0.1356),  # la nuit d'avant un jour rouge reste bleue
    ("2026-12-07T06:00", "rouge_hp", 0.7295),
    ("2026-12-07T21:59", "rouge_hp", 0.7295),
    ("2026-12-07T22:00", "rouge_hc", 0.1615),
    ("2026-12-08T03:00", "rouge_hc", 0.1615),
    ("2026-12-09T05:59", "rouge_hc", 0.1615),  # et la nuit d'après reste rouge
    ("2026-12-09T06:00", "blanc_hp", 0.1921),
    ("2026-12-10T06:00", None, None),  # couleur pas encore annoncée : pas de prix inventé
])
def test_tempo(quand, attendu, prix):
    contrat = Contrat("tempo", 9)
    assert nom(contrat, quand) == attendu
    assert prix_kwh(contrat, attendu, GRILLE) == prix


@pytest.mark.parametrize(("quand", "attendu", "prix"), [
    ("2026-12-07T06:59", "ejp_normal", 0.1789),
    ("2026-12-07T07:00", "ejp_pointe", 0.4324),
    ("2026-12-08T00:59", "ejp_pointe", 0.4324),  # la pointe finit à 1 h le lendemain
    ("2026-12-08T01:00", "ejp_normal", 0.1789),
    ("2026-12-08T12:00", "ejp_normal", 0.1789),
    ("2026-12-09T12:00", None, None),
    ("2026-12-09T03:00", "ejp_normal", 0.1789),  # jamais de pointe à cette heure, même sans annonce
])
def test_ejp(quand, attendu, prix):
    contrat = Contrat("ejp", 9)
    assert nom(contrat, quand) == attendu
    assert prix_kwh(contrat, attendu, GRILLE) == prix


def test_heures_creuses_ete_hiver():
    contrat = Contrat("hc", 6, lire_plages("22h30-6h30"), lire_plages("2h-7h, 12h-15h"))
    assert nom(contrat, "2026-12-07T22:29") == "hp"
    assert nom(contrat, "2026-12-07T22:30") == "hc"
    assert nom(contrat, "2026-12-07T13:00") == "hp"
    assert nom(contrat, "2026-07-07T13:00") == "hc"
    assert nom(contrat, "2026-07-07T23:00") == "hp"
    assert prix_kwh(contrat, "hp", GRILLE) == 0.2142


def test_prix_du_foyer():
    contrat = Contrat("hc", 6, lire_plages("22h-6h"), prix={"hp": 0.2011, "hc": 0.1502})
    assert prix_kwh(contrat, "hp", GRILLE) == 0.2011
    assert prix_kwh(contrat, "hc", None) == 0.1502
    assert abonnement(contrat, GRILLE) is None  # offre de marché : abonnement inconnu, pas celui d'EDF


def test_base_et_abonnement():
    assert prix_kwh(Contrat("base", 9), "base", GRILLE) == 0.1985
    assert abonnement(Contrat("tempo", 9), GRILLE) == 19.7
    assert abonnement(Contrat("tempo", 3), GRILLE) is None
    assert prix_kwh(Contrat("base", 9), "base", None) is None


@pytest.mark.parametrize(("contrat", "quand", "attendu"), [
    (Contrat("tempo", 9), "2026-12-07T03:00", "2026-12-07T06:00"),
    (Contrat("tempo", 9), "2026-12-07T06:00", "2026-12-07T22:00"),
    (Contrat("tempo", 9), "2026-12-08T23:00", "2026-12-09T06:00"),
    (Contrat("ejp", 9), "2026-12-07T01:00", "2026-12-07T07:00"),
    (Contrat("ejp", 9), "2026-12-07T12:00", "2026-12-08T01:00"),
    (Contrat("hc", 6, lire_plages("22h30-6h30")), "2026-12-07T12:00", "2026-12-07T22:30"),
    (Contrat("hc", 6, lire_plages("22h30-6h30")), "2026-12-07T23:00", "2026-12-08T06:30"),
    (Contrat("ejp", 9), "2026-12-08T12:00", None),  # le 9 n'est pas annoncé : pas de changement supposé
    (Contrat("tempo", 9), "2026-12-10T03:00", "2026-12-10T06:00"),  # 6 h change toujours le prix, couleur connue ou non
    (Contrat("base", 6), "2026-12-07T12:00", None),
    # 31 mars à minuit : les heures creuses d'été commencent, 23 h redevient une heure pleine
    (Contrat("hc", 6, lire_plages("22h-6h"), lire_plages("12h-18h")), "2027-03-31T23:00", "2027-04-01T00:00"),
])
def test_prochaine_bascule(contrat, quand, attendu):
    obtenu = prochaine_bascule(contrat, a(quand), lambda q: periode(contrat, q, COULEURS.get, EJP.get))
    assert obtenu == (a(attendu) if attendu else None)


@pytest.mark.parametrize(("quand", "attendu"), [
    ("2026-12-10T05:59", True),
    ("2026-12-10T06:00", False),  # couleur du 10 pas encore publiée : on sait quand même que ce sont des heures pleines
    ("2026-12-10T21:59", False),
    ("2026-12-10T22:00", True),
    ("2026-12-07T06:00", False),  # couleur connue (rouge) : même réponse
])
def test_heures_creuses_tempo_sans_couleur(quand, attendu):
    """Audit du 17/12/2026 : à 6 h, une couleur inconnue rendait le capteur « heures creuses » inconnu, et le
    modèle du chauffe-eau ne recevait aucun ordre d'arrêt."""
    assert heures_creuses(Contrat("tempo", 9), a(quand), COULEURS.get, EJP.get) is attendu


def test_heures_creuses_autres_contrats():
    hc = Contrat("hc", 6, lire_plages("22h30-6h30"))
    assert heures_creuses(hc, a("2026-12-07T22:30"), COULEURS.get, EJP.get) is True
    assert heures_creuses(hc, a("2026-12-07T22:29"), COULEURS.get, EJP.get) is False

