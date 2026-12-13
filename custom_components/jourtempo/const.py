"""Constantes de l'intégration Jour Tempo."""

from datetime import timedelta

DOMAIN = "jourtempo"
NAME = "Jour Tempo"

URL_API = "https://jourtempo.fr/api/v1/"
URL_TEMPO = URL_API + "tempo.json"
URL_EJP = URL_API + "ejp.json"
URL_PP = URL_API + "pp.json"
URL_TARIFS = URL_API + "tarifs.json"
URL_DOC = "https://jourtempo.fr/api/"

# Sans ce User-Agent explicite, Cloudflare refuse les clients HTTP génériques.
USER_AGENT = "ha-jourtempo/1.1"

SCAN_INTERVAL = timedelta(minutes=15)
TARIFS_INTERVAL = timedelta(hours=6)  # la grille change deux fois par an
FUSEAU = "Europe/Paris"

# L'API change de date à minuit, pas le contrat : un jour Tempo va de 6 h à 6 h,
# la pointe d'un jour EJP va de 7 h à 1 h. Décalage à retirer à l'heure pour avoir le jour facturé.
DEBUT_JOUR = {"tempo": timedelta(hours=6), "ejp": timedelta(hours=1)}
REQUEST_TIMEOUT = 20

ATTRIBUTION = "Couleurs Tempo et jours PP : RTE. Jours EJP et prix : EDF. Diffusé par Jour Tempo (jourtempo.fr)"

COULEURS = ["bleu", "blanc", "rouge"]
COULEURS_EN = {"bleu": "blue", "blanc": "white", "rouge": "red"}
# Valeurs de l'API EJP, avec des tirets remplacés par des soulignés pour les traductions.
EJP_ETATS = ["ejp", "normal", "non_verifie", "hors_saison"]

CONF_CONTRAT = "contrat"
CONF_PUISSANCE = "puissance"
CONF_PLAGES = "heures_creuses"
CONF_PLAGES_ETE = "heures_creuses_ete"
CONF_PRIX_BASE = "prix_base"
CONF_PRIX_HP = "prix_hp"
CONF_PRIX_HC = "prix_hc"
