"""Constantes de l'intégration Jour Tempo."""

from datetime import timedelta

DOMAIN = "jourtempo"
NAME = "Jour Tempo"

URL_TEMPO = "https://jourtempo.fr/api/v1/tempo.json"
URL_EJP = "https://jourtempo.fr/api/v1/ejp.json"
URL_DOC = "https://jourtempo.fr/api/"

# Sans ce User-Agent explicite, Cloudflare refuse les clients HTTP génériques.
USER_AGENT = "ha-jourtempo/1.0"

SCAN_INTERVAL = timedelta(minutes=15)
FUSEAU = "Europe/Paris"

# L'API change de date à minuit, pas le contrat : un jour Tempo va de 6 h à 6 h,
# la pointe d'un jour EJP va de 7 h à 1 h. Décalage à retirer à l'heure pour avoir le jour facturé.
DEBUT_JOUR = {"tempo": timedelta(hours=6), "ejp": timedelta(hours=1)}
REQUEST_TIMEOUT = 20

ATTRIBUTION = "Couleurs Tempo : RTE. Jours EJP : EDF. Diffusé par Jour Tempo (jourtempo.fr)"

COULEURS = ["bleu", "blanc", "rouge"]
# Valeurs de l'API EJP, avec des tirets remplacés par des soulignés pour les traductions.
EJP_ETATS = ["ejp", "normal", "non_verifie", "hors_saison"]
