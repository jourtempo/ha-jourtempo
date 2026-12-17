"""Tests : config flow, capteurs, péremption, panne."""

from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.jourtempo.const import (
    DOMAIN,
    URL_EJP,
    URL_PP,
    URL_TARIFS,
    URL_TEMPO,
    USER_AGENT,
)
from custom_components.jourtempo.coordinator import jour_facture
from custom_components.jourtempo.diagnostics import async_get_config_entry_diagnostics

TEMPO = {
    "api": "v1",
    "perime_apres": "2026-12-04T12:00:00+01:00",
    "aujourdhui": {"date": "2026-12-03", "code": "blanc", "libelle": "Blanc"},
    "demain": {"date": "2026-12-04", "code": "rouge", "libelle": "Rouge"},
    "saison": {
        "periode": "2026-2027",
        "compteurs": {
            "bleu": {"quota": 300, "tombes": 80, "restants": 220},
            "blanc": {"quota": 43, "tombes": 5, "restants": 38},
            "rouge": {"quota": 22, "tombes": 3, "restants": 19},
        },
    },
}
EJP = {
    "api": "v1",
    "perime_apres": "2026-12-04T12:00:00+01:00",
    "aujourdhui": {"date": "2026-12-03", "ejp": False, "code": "normal", "libelle": "Jour normal"},
    "demain": {"date": "2026-12-04", "ejp": None, "code": "non-verifie", "libelle": "Pas encore publié"},
    "saison": {"periode": "2026-2027", "compteurs": {"ejp": {"quota": 22, "tombes": 4, "restants": 18}}},
}
MAINTENANT = "2026-12-03T14:00:00+01:00"


PP = {"api": "v1", "perime_apres": "2026-12-04T12:00:00+01:00", "calendrier": {}}
TARIFS = {
    "api": "v1", "applicable_le": "2026-08-01", "a_verifier": False,
    "options": {
        "base": {"abonnement": {"6": 15.86}, "kwh": {"6": 0.2001}},
        "hc": {"abonnement": {"6": 15.86}, "kwh": {"hp": 0.2142, "hc": 0.1589}},
        "tempo": {"abonnement": {"9": 19.7}, "kwh": {
            "bleu": {"hc": 0.1356, "hp": 0.1654}, "blanc": {"hc": 0.1536, "hp": 0.1921}, "rouge": {"hc": 0.1615, "hp": 0.7295}}},
        "ejp": {"abonnement": {"9": 19.52}, "kwh": {"normal": 0.1789, "pointe": 0.4324}},
    },
}


def _api(aioclient_mock: AiohttpClientMocker, tempo=TEMPO, ejp=EJP, pp=PP, tarifs=TARIFS) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.get(URL_TEMPO, json=tempo)
    aioclient_mock.get(URL_EJP, json=ejp)
    aioclient_mock.get(URL_PP, json=pp)
    aioclient_mock.get(URL_TARIFS, json=tarifs)


async def _installer(hass: HomeAssistant, **options) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Jour Tempo", data={}, options=options, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.mark.freeze_time(MAINTENANT)
async def test_config_flow(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    _api(aioclient_mock)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    # Valider sans rien toucher : les couleurs seulement, comme avant la 1.1.
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Jour Tempo"
    assert result["options"] == {"contrat": "aucun", "puissance": 6}
    assert hass.states.get("sensor.jourtempo_prix_kwh") is None
    await hass.async_block_till_done()
    # Une seule instance possible.
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.ABORT


async def test_config_flow_injoignable(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(URL_TEMPO, status=403)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


@pytest.mark.freeze_time(MAINTENANT)
async def test_capteurs(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    _api(aioclient_mock)
    await _installer(hass)
    attendu = {
        "sensor.jourtempo_couleur_aujourdhui": "blanc",
        "sensor.jourtempo_couleur_demain": "rouge",
        "sensor.jourtempo_jours_restants_bleu": "220",
        "sensor.jourtempo_jours_restants_blanc": "38",
        "sensor.jourtempo_jours_restants_rouge": "19",
        "sensor.jourtempo_ejp_aujourdhui": "normal",
        "sensor.jourtempo_ejp_demain": "non_verifie",
        "sensor.jourtempo_ejp_jours_restants": "18",
        "binary_sensor.jourtempo_demain_rouge": "on",
    }
    for entity_id, etat in attendu.items():
        state = hass.states.get(entity_id)
        assert state is not None, entity_id
        assert state.state == etat, (entity_id, state.state)
    # User-Agent explicite, sinon Cloudflare répond 403.
    for _method, _url, _data, headers in aioclient_mock.mock_calls:
        assert headers["User-Agent"] == USER_AGENT


@pytest.mark.freeze_time(MAINTENANT)
async def test_demain_inconnu(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    tempo = {**TEMPO, "demain": {"date": "2026-12-04", "code": "inconnu", "libelle": "Pas encore annoncée"}}
    _api(aioclient_mock, tempo=tempo)
    await _installer(hass)
    assert hass.states.get("sensor.jourtempo_couleur_demain").state == "unknown"
    assert hass.states.get("binary_sensor.jourtempo_demain_rouge").state == "unknown"
    assert hass.states.get("sensor.jourtempo_couleur_aujourdhui").state == "blanc"


@pytest.mark.freeze_time(MAINTENANT)
async def test_perime_puis_panne(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    _api(aioclient_mock)
    await _installer(hass)
    assert hass.states.get("sensor.jourtempo_couleur_aujourdhui").state == "blanc"

    # Panne de l'API : la dernière valeur reste tant qu'elle n'est pas périmée.
    aioclient_mock.clear_requests()
    for url in (URL_TEMPO, URL_EJP, URL_PP, URL_TARIFS):
        aioclient_mock.get(url, status=500)
    freezer.tick(timedelta(minutes=16))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("sensor.jourtempo_couleur_aujourdhui").state == "blanc"

    # Au-delà de perime_apres : inconnu partout.
    freezer.move_to("2026-12-04T12:05:00+01:00")
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    for entity_id in (
        "sensor.jourtempo_couleur_aujourdhui",
        "sensor.jourtempo_couleur_demain",
        "sensor.jourtempo_jours_restants_rouge",
        "sensor.jourtempo_ejp_demain",
        "binary_sensor.jourtempo_demain_rouge",
    ):
        assert hass.states.get(entity_id).state == "unknown", entity_id

    # Retour de l'API : les valeurs reviennent.
    _api(aioclient_mock, tempo={**TEMPO, "perime_apres": "2026-12-05T12:00:00+01:00"})
    freezer.tick(timedelta(minutes=16))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    # Le fichier date de la veille : la couleur du 4 décembre se lit dans son bloc « demain ».
    assert hass.states.get("sensor.jourtempo_couleur_aujourdhui").state == "rouge"


@pytest.mark.freeze_time(MAINTENANT)
async def test_dechargement(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    _api(aioclient_mock)
    entry = await _installer(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.NOT_LOADED


# --- Jour facturé : Tempo de 6 h à 6 h, pointe EJP de 7 h à 1 h (signalé dans l'issue n° 1) ---

# Réponses réelles de l'API dans la nuit du 6 au 7 décembre 2026, après son passage de minuit.
NUIT_TEMPO = {
    **TEMPO,
    "perime_apres": "2026-12-08T12:00:00+01:00",
    "aujourdhui": {"date": "2026-12-07", "code": "rouge", "libelle": "Rouge"},
    "demain": {"date": "2026-12-08", "code": "inconnu", "libelle": "Pas encore annoncée"},
    "legende": {"bleu": "Bleu", "blanc": "Blanc", "rouge": "Rouge", "inconnu": "Pas encore annoncée"},
    "calendrier": {"2026-12-05": "bleu", "2026-12-06": "bleu", "2026-12-07": "rouge"},
}
NUIT_EJP = {
    **EJP,
    "perime_apres": "2026-12-10T12:00:00+01:00",
    "aujourdhui": {"date": "2026-12-09", "ejp": False, "code": "normal", "libelle": "Jour normal"},
    "demain": {"date": "2026-12-10", "ejp": None, "code": "non-verifie", "libelle": "Pas encore publié"},
    "jours": {"2026-12-07": {"ejp": False}, "2026-12-08": {"ejp": True}, "2026-12-09": {"ejp": False}},
}


def _etat(hass: HomeAssistant, entity_id: str) -> str:
    return hass.states.get(entity_id).state


async def _avancer(hass: HomeAssistant, freezer: FrozenDateTimeFactory, quand: str) -> None:
    freezer.move_to(quand)
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.freeze_time("2026-12-07T00:08:00+01:00")
async def test_tempo_bascule_a_6_h(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """De minuit à 6 h : la couleur de la veille, et le jour rouge reste « demain »."""
    _api(aioclient_mock, tempo=NUIT_TEMPO)
    await _installer(hass)
    for quand in ("2026-12-07T00:08:00+01:00", "2026-12-07T03:00:00+01:00", "2026-12-07T05:59:00+01:00"):
        await _avancer(hass, freezer, quand)
        assert _etat(hass, "sensor.jourtempo_couleur_aujourdhui") == "bleu", quand
        assert _etat(hass, "sensor.jourtempo_couleur_demain") == "rouge", quand
        assert _etat(hass, "binary_sensor.jourtempo_demain_rouge") == "on", quand
    auj = hass.states.get("sensor.jourtempo_couleur_aujourdhui")
    assert auj.attributes["date"] == "2026-12-06"
    assert auj.attributes["libelle"] == "Bleu"
    assert hass.states.get("sensor.jourtempo_couleur_demain").attributes["date"] == "2026-12-07"

    # 6 h pile : bascule sans attendre la lecture suivante de l'API.
    lectures = len(aioclient_mock.mock_calls)
    aioclient_mock.clear_requests()
    for url in (URL_TEMPO, URL_EJP, URL_PP, URL_TARIFS):
        aioclient_mock.get(url, status=500)
    assert lectures
    await _avancer(hass, freezer, "2026-12-07T06:00:00+01:00")
    assert _etat(hass, "sensor.jourtempo_couleur_aujourdhui") == "rouge"
    assert _etat(hass, "sensor.jourtempo_couleur_demain") == "unknown"
    assert _etat(hass, "binary_sensor.jourtempo_demain_rouge") == "unknown"


@pytest.mark.freeze_time("2026-12-06T23:59:00+01:00")
async def test_tempo_avant_minuit(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Juste avant minuit, l'API et la facture disent la même chose."""
    _api(aioclient_mock, tempo={
        **NUIT_TEMPO,
        "aujourdhui": {"date": "2026-12-06", "code": "bleu", "libelle": "Bleu"},
        "demain": {"date": "2026-12-07", "code": "rouge", "libelle": "Rouge"},
    })
    await _installer(hass)
    assert _etat(hass, "sensor.jourtempo_couleur_aujourdhui") == "bleu"
    assert _etat(hass, "sensor.jourtempo_couleur_demain") == "rouge"


@pytest.mark.freeze_time("2026-12-07T02:00:00+01:00")
async def test_tempo_api_en_retard(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Une réponse d'avant minuit encore en cache donne le même résultat."""
    _api(aioclient_mock, tempo={
        **NUIT_TEMPO,
        "aujourdhui": {"date": "2026-12-06", "code": "bleu", "libelle": "Bleu"},
        "demain": {"date": "2026-12-07", "code": "rouge", "libelle": "Rouge"},
    })
    await _installer(hass)
    assert _etat(hass, "sensor.jourtempo_couleur_aujourdhui") == "bleu"
    assert _etat(hass, "sensor.jourtempo_couleur_demain") == "rouge"


@pytest.mark.freeze_time("2026-12-09T00:30:00+01:00")
async def test_ejp_jusqu_a_1_h(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """La pointe d'un jour EJP finit à 1 h, pas à minuit."""
    _api(aioclient_mock, tempo={**NUIT_TEMPO, "perime_apres": "2026-12-10T12:00:00+01:00"}, ejp=NUIT_EJP)
    await _installer(hass)
    assert _etat(hass, "sensor.jourtempo_ejp_aujourdhui") == "ejp"
    assert _etat(hass, "sensor.jourtempo_ejp_demain") == "normal"
    await _avancer(hass, freezer, "2026-12-09T01:00:00+01:00")
    assert _etat(hass, "sensor.jourtempo_ejp_aujourdhui") == "normal"
    assert _etat(hass, "sensor.jourtempo_ejp_demain") == "non_verifie"


@pytest.mark.parametrize(
    ("quand", "jour"),
    [
        ("2027-03-28T01:30:00+01:00", "2027-03-27"),  # nuit du passage à l'heure d'été
        ("2027-03-28T05:59:00+02:00", "2027-03-27"),
        ("2027-03-28T06:00:00+02:00", "2027-03-28"),
        ("2026-10-25T05:59:00+01:00", "2026-10-24"),  # nuit du retour à l'heure d'hiver
        ("2026-10-25T06:00:00+01:00", "2026-10-25"),
        ("2026-12-07T04:59:00+00:00", "2026-12-06"),  # instance réglée sur un autre fuseau
        ("2026-12-07T05:00:00+00:00", "2026-12-07"),
    ],
)
def test_jour_facture(freezer: FrozenDateTimeFactory, quand: str, jour: str) -> None:
    freezer.move_to(quand)
    assert jour_facture("tempo", ZoneInfo("Europe/Paris")).isoformat() == jour


# --- Version 1.1 : contrat, prix, jours rouges annoncés plus tôt, calendriers ---


async def _configurer(hass: HomeAssistant, *etapes: dict) -> dict:
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    for saisie in etapes:
        flow = await hass.config_entries.flow.async_configure(flow["flow_id"], saisie)
    await hass.async_block_till_done()
    return flow


@pytest.mark.freeze_time("2026-12-07T05:58:00+01:00")
async def test_prix_tempo(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """Le prix change à la minute : bleu creux la nuit, rouge plein à 6 h, rouge creux à 22 h."""
    _api(aioclient_mock, tempo=NUIT_TEMPO)
    assert (await _configurer(hass, {"contrat": "tempo", "puissance": "9"}))["type"] is FlowResultType.CREATE_ENTRY
    prix = hass.states.get("sensor.jourtempo_prix_kwh")
    assert prix.state == "0.1356"
    assert prix.attributes["unit_of_measurement"] == "EUR/kWh"  # exigé par le tableau de bord Énergie
    assert prix.attributes["periode"] == "bleu_hc"
    assert prix.attributes["prochain_prix"] == 0.7295
    assert prix.attributes["grille_du"] == "2026-08-01"
    assert _etat(hass, "sensor.jourtempo_abonnement") == "19.7"
    assert _etat(hass, "sensor.jourtempo_periode") == "bleu_hc"
    assert _etat(hass, "binary_sensor.jourtempo_heures_creuses") == "on"
    assert _etat(hass, "binary_sensor.jourtempo_prix_fort") == "off"
    assert _etat(hass, "sensor.jourtempo_prochain_changement") == "2026-12-07T05:00:00+00:00"

    await _avancer(hass, freezer, "2026-12-07T06:00:00+01:00")
    assert _etat(hass, "sensor.jourtempo_prix_kwh") == "0.7295"
    assert _etat(hass, "sensor.jourtempo_periode") == "rouge_hp"
    assert _etat(hass, "binary_sensor.jourtempo_heures_creuses") == "off"
    assert _etat(hass, "binary_sensor.jourtempo_prix_fort") == "on"
    assert _etat(hass, "sensor.jourtempo_prochain_changement") == "2026-12-07T21:00:00+00:00"

    await _avancer(hass, freezer, "2026-12-07T22:00:00+01:00")
    assert _etat(hass, "sensor.jourtempo_prix_kwh") == "0.1615"
    assert _etat(hass, "binary_sensor.jourtempo_prix_fort") == "off"


@pytest.mark.freeze_time("2026-12-09T00:30:00+01:00")
async def test_prix_ejp(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory) -> None:
    _api(aioclient_mock, ejp=NUIT_EJP)
    await _installer(hass, contrat="ejp", puissance=9)
    assert _etat(hass, "sensor.jourtempo_prix_kwh") == "0.4324"
    assert _etat(hass, "binary_sensor.jourtempo_prix_fort") == "on"
    await _avancer(hass, freezer, "2026-12-09T01:00:00+01:00")
    assert _etat(hass, "sensor.jourtempo_prix_kwh") == "0.1789"
    assert hass.states.get("binary_sensor.jourtempo_heures_creuses") is None


@pytest.mark.freeze_time("2026-12-03T22:29:00+01:00")
async def test_heures_creuses(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    _api(aioclient_mock)
    flow = await _configurer(hass, {"contrat": "hc", "puissance": "6"})
    assert flow["step_id"] == "hc"
    flow = await hass.config_entries.flow.async_configure(flow["flow_id"], {"heures_creuses": "la nuit"})
    assert flow["errors"] == {"heures_creuses": "plages_invalides"}
    flow = await hass.config_entries.flow.async_configure(flow["flow_id"], {"heures_creuses": "22h30-6h30", "prix_hp": 0.2})
    assert flow["errors"] == {"base": "deux_prix"}
    flow = await hass.config_entries.flow.async_configure(flow["flow_id"], {"heures_creuses": "22h30-6h30"})
    assert flow["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert _etat(hass, "sensor.jourtempo_prix_kwh") == "0.2142"
    await _avancer(hass, freezer, "2026-12-03T22:30:00+01:00")
    assert _etat(hass, "sensor.jourtempo_prix_kwh") == "0.1589"
    assert _etat(hass, "binary_sensor.jourtempo_heures_creuses") == "on"


@pytest.mark.freeze_time(MAINTENANT)
async def test_changer_de_contrat(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Une installation 1.0 garde tout, puis gagne le prix ; revenir en arrière retire les capteurs de prix."""
    _api(aioclient_mock)
    entry = await _installer(hass)
    assert hass.states.get("sensor.jourtempo_prix_kwh") is None
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"contrat": "base", "puissance": "6"})
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"prix_base": 0.1944})
    assert flow["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert _etat(hass, "sensor.jourtempo_prix_kwh") == "0.1944"
    assert hass.states.get("sensor.jourtempo_prix_kwh").attributes["source"] == "prix saisi"
    assert _etat(hass, "sensor.jourtempo_abonnement") == "unknown"
    assert _etat(hass, "sensor.jourtempo_couleur_demain") == "rouge"

    flow = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(flow["flow_id"], {"contrat": "aucun", "puissance": "6"})
    await hass.async_block_till_done()
    assert hass.states.get("sensor.jourtempo_prix_kwh") is None
    assert _etat(hass, "sensor.jourtempo_couleur_demain") == "rouge"


@pytest.mark.freeze_time("2026-12-06T13:00:00+01:00")
async def test_rouge_deux_jours_avant(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Cas réel : le 8 décembre a été signalé par RTE dès le 6 à midi, la couleur officielle n'est venue que le 7."""
    tempo = {**NUIT_TEMPO, "perime_apres": "2026-12-07T12:00:00+01:00",
             "aujourdhui": {"date": "2026-12-06", "code": "bleu", "libelle": "Bleu"},
             "demain": {"date": "2026-12-07", "code": "rouge", "libelle": "Rouge"}}
    pp = {**PP, "perime_apres": "2026-12-07T12:00:00+01:00",
          "calendrier": {"2026-12-07": "pp", "2026-12-08": "pp", "2026-12-09": "attente"}}
    _api(aioclient_mock, tempo=tempo, pp=pp)
    await _installer(hass)
    demain, apres = (hass.states.get(f"binary_sensor.jourtempo_{x}_rouge") for x in ("demain", "apres_demain"))
    assert (demain.state, demain.attributes["source"]) == ("on", "couleur officielle")
    assert (apres.state, apres.attributes["source"]) == ("on", "signal PP de RTE")
    assert apres.attributes["date"] == "2026-12-08"


@pytest.mark.freeze_time("2026-12-07T09:45:00+01:00")
async def test_pas_rouge_avant_la_couleur(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """« Non PP » : demain n'est pas rouge, même si la couleur (blanc ou bleu) n'est pas encore connue."""
    pp = {**PP, "perime_apres": "2026-12-08T12:00:00+01:00", "calendrier": {"2026-12-08": "non-pp", "2026-12-09": "attente"}}
    _api(aioclient_mock, tempo=NUIT_TEMPO, pp=pp)
    await _installer(hass)
    assert _etat(hass, "sensor.jourtempo_couleur_demain") == "unknown"
    assert _etat(hass, "binary_sensor.jourtempo_demain_rouge") == "off"
    assert _etat(hass, "binary_sensor.jourtempo_apres_demain_rouge") == "unknown"


@pytest.mark.freeze_time("2026-12-07T12:30:00+01:00")
async def test_calendriers(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    pp = {**PP, "perime_apres": "2026-12-08T12:00:00+01:00", "calendrier": {"2026-12-07": "pp", "2026-12-08": "pp"}}
    _api(aioclient_mock, tempo=NUIT_TEMPO, ejp=NUIT_EJP, pp=pp)
    await _installer(hass)
    assert _etat(hass, "calendar.jourtempo_tempo") == "on"
    reponse = await hass.services.async_call(
        "calendar", "get_events",
        {"entity_id": ["calendar.jourtempo_tempo", "calendar.jourtempo_ejp"],
         "start_date_time": "2026-12-01T00:00:00+01:00", "end_date_time": "2026-12-31T00:00:00+01:00"},
        blocking=True, return_response=True,
    )
    tempo, ejp = (reponse[f"calendar.jourtempo_{x}"]["events"] for x in ("tempo", "ejp"))
    assert [(e["start"], e["end"], e["summary"]) for e in tempo] == [
        ("2026-12-07T06:00:00+01:00", "2026-12-08T06:00:00+01:00", "Jour rouge Tempo"),
        ("2026-12-08T06:00:00+01:00", "2026-12-09T06:00:00+01:00", "Jour rouge Tempo (signal RTE)"),
    ]
    assert [(e["start"], e["end"]) for e in ejp] == [("2026-12-08T07:00:00+01:00", "2026-12-09T01:00:00+01:00")]


# --- Audit du 17/12/2026 : couleur inconnue à 6 h, signal PP périmé seul, calendriers périmés ---


@pytest.mark.freeze_time("2026-12-07T05:58:00+01:00")
async def test_heures_creuses_tempo_sans_couleur(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """Couleur du jour pas encore publiée à 6 h : les heures creuses finissent quand même à 6 h (chauffe-eau arrêté)."""
    tempo = {**NUIT_TEMPO, "aujourdhui": {"date": "2026-12-07", "code": "inconnu", "libelle": "Pas encore annoncée"},
             "calendrier": {"2026-12-05": "bleu", "2026-12-06": "bleu"}}
    _api(aioclient_mock, tempo=tempo)
    assert (await _configurer(hass, {"contrat": "tempo", "puissance": "9"}))["type"] is FlowResultType.CREATE_ENTRY
    assert _etat(hass, "binary_sensor.jourtempo_heures_creuses") == "on"
    await _avancer(hass, freezer, "2026-12-07T06:00:00+01:00")
    assert _etat(hass, "binary_sensor.jourtempo_heures_creuses") == "off"
    assert _etat(hass, "sensor.jourtempo_prix_kwh") == "unknown"  # le prix, lui, reste inconnu
    await _avancer(hass, freezer, "2026-12-07T21:59:00+01:00")
    await _avancer(hass, freezer, "2026-12-07T22:00:00+01:00")
    assert _etat(hass, "binary_sensor.jourtempo_heures_creuses") == "on"


@pytest.mark.freeze_time("2026-12-06T11:50:00+01:00")
async def test_signal_pp_perime_seul(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """Le fichier PP expire seul à midi : « après-demain rouge » devient inconnu à la minute, sans attendre la relève."""
    tempo = {**NUIT_TEMPO, "aujourdhui": {"date": "2026-12-06", "code": "bleu", "libelle": "Bleu"},
             "demain": {"date": "2026-12-07", "code": "rouge", "libelle": "Rouge"}}
    pp = {**PP, "perime_apres": "2026-12-06T12:00:00+01:00", "calendrier": {"2026-12-08": "pp"}}
    _api(aioclient_mock, tempo=tempo, pp=pp)
    await _installer(hass)
    assert _etat(hass, "binary_sensor.jourtempo_apres_demain_rouge") == "on"
    await _avancer(hass, freezer, "2026-12-06T11:59:00+01:00")  # premier passage de la minute : état mémorisé
    assert _etat(hass, "binary_sensor.jourtempo_apres_demain_rouge") == "on"
    await _avancer(hass, freezer, "2026-12-06T12:01:00+01:00")  # pas de relève avant 12:05 : seule l'échéance compte
    assert _etat(hass, "binary_sensor.jourtempo_apres_demain_rouge") == "unknown"


@pytest.mark.freeze_time("2026-12-07T12:30:00+01:00")
async def test_calendriers_perimes(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """Panne : au-delà de perime_apres, plus de jour rouge ni de jour EJP en cours ou à venir ; les jours finis restent."""
    tempo = {**NUIT_TEMPO, "calendrier": {**NUIT_TEMPO["calendrier"], "2026-12-08": "rouge"}}
    ejp = {**NUIT_EJP, "perime_apres": "2026-12-08T12:00:00+01:00",
           "jours": {"2026-12-07": {"ejp": True}, "2026-12-08": {"ejp": True}}}
    _api(aioclient_mock, tempo=tempo, ejp=ejp)
    await _installer(hass)
    aioclient_mock.clear_requests()
    for url in (URL_TEMPO, URL_EJP, URL_PP, URL_TARIFS):
        aioclient_mock.get(url, status=500)
    await _avancer(hass, freezer, "2026-12-08T12:05:00+01:00")
    reponse = await hass.services.async_call(
        "calendar", "get_events",
        {"entity_id": ["calendar.jourtempo_tempo", "calendar.jourtempo_ejp"],
         "start_date_time": "2026-12-01T00:00:00+01:00", "end_date_time": "2026-12-31T00:00:00+01:00"},
        blocking=True, return_response=True,
    )
    tempo_ev, ejp_ev = (reponse[f"calendar.jourtempo_{x}"]["events"] for x in ("tempo", "ejp"))
    assert [e["start"] for e in tempo_ev] == ["2026-12-07T06:00:00+01:00"]
    assert [e["start"] for e in ejp_ev] == ["2026-12-07T07:00:00+01:00"]
    assert _etat(hass, "calendar.jourtempo_tempo") == "off"


@pytest.mark.freeze_time("2026-12-07T09:00:00+01:00")
async def test_calendrier_pp_sur_couleur_inconnue(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Une date notée « inconnu » dans le calendrier Tempo reçoit quand même l'annonce PP de RTE."""
    tempo = {**NUIT_TEMPO, "calendrier": {**NUIT_TEMPO["calendrier"], "2026-12-08": "inconnu"}}
    pp = {**PP, "perime_apres": "2026-12-08T12:00:00+01:00", "calendrier": {"2026-12-08": "pp"}}
    _api(aioclient_mock, tempo=tempo, pp=pp)
    await _installer(hass)
    reponse = await hass.services.async_call(
        "calendar", "get_events",
        {"entity_id": ["calendar.jourtempo_tempo"],
         "start_date_time": "2026-12-08T07:00:00+01:00", "end_date_time": "2026-12-10T00:00:00+01:00"},
        blocking=True, return_response=True,
    )
    assert [e["summary"] for e in reponse["calendar.jourtempo_tempo"]["events"]] == ["Jour rouge Tempo (signal RTE)"]


@pytest.mark.freeze_time("2026-12-09T00:58:00+01:00")
async def test_pp_mal_forme_ne_bloque_pas_les_bascules(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """Un perime_apres PP mal typé ne doit pas empêcher la fin de la pointe EJP à 1 h."""
    _api(aioclient_mock, ejp=NUIT_EJP, pp={**PP, "perime_apres": 123})
    assert (await _configurer(hass, {"contrat": "ejp", "puissance": "9"}))["type"] is FlowResultType.CREATE_ENTRY
    await _avancer(hass, freezer, "2026-12-09T00:59:00+01:00")
    assert _etat(hass, "sensor.jourtempo_prix_kwh") == "0.4324"
    await _avancer(hass, freezer, "2026-12-09T01:00:00+01:00")
    assert _etat(hass, "sensor.jourtempo_prix_kwh") == "0.1789"


@pytest.mark.freeze_time("2026-12-06T11:45:30+01:00")
async def test_pp_valable_peu_avant_son_echeance(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """PP périmé, puis une relève apporte un PP valable 20 secondes : son échéance est vue à la minute suivante."""
    tempo = {**NUIT_TEMPO, "aujourdhui": {"date": "2026-12-06", "code": "bleu", "libelle": "Bleu"},
             "demain": {"date": "2026-12-07", "code": "rouge", "libelle": "Rouge"}}
    pp = {**PP, "perime_apres": "2026-12-06T11:00:00+01:00", "calendrier": {"2026-12-08": "pp"}}
    _api(aioclient_mock, tempo=tempo, pp=pp)
    await _installer(hass)
    await _avancer(hass, freezer, "2026-12-06T11:59:00+01:00")
    assert _etat(hass, "binary_sensor.jourtempo_apres_demain_rouge") == "unknown"
    _api(aioclient_mock, tempo=tempo, pp={**pp, "perime_apres": "2026-12-06T12:00:50+01:00"})
    await _avancer(hass, freezer, "2026-12-06T12:00:00+01:00")
    await _avancer(hass, freezer, "2026-12-06T12:00:35+01:00")  # relève (prévue 15 min après 11:45:30)
    assert _etat(hass, "binary_sensor.jourtempo_apres_demain_rouge") == "on"
    await _avancer(hass, freezer, "2026-12-06T12:01:00+01:00")
    assert _etat(hass, "binary_sensor.jourtempo_apres_demain_rouge") == "unknown"


@pytest.mark.freeze_time("2026-12-07T12:30:00+01:00")
async def test_calendrier_pp_ne_contredit_pas_la_couleur_officielle(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Bleu annoncé pour le 8 dans le bloc « demain » (calendrier encore « inconnu ») : pas d'annonce rouge PP."""
    tempo = {**NUIT_TEMPO, "demain": {"date": "2026-12-08", "code": "bleu", "libelle": "Bleu"},
             "calendrier": {**NUIT_TEMPO["calendrier"], "2026-12-08": "inconnu"}}
    pp = {**PP, "perime_apres": "2026-12-08T12:00:00+01:00", "calendrier": {"2026-12-08": "pp"}}
    _api(aioclient_mock, tempo=tempo, pp=pp)
    await _installer(hass)
    reponse = await hass.services.async_call(
        "calendar", "get_events",
        {"entity_id": ["calendar.jourtempo_tempo"],
         "start_date_time": "2026-12-08T07:00:00+01:00", "end_date_time": "2026-12-10T00:00:00+01:00"},
        blocking=True, return_response=True,
    )
    assert reponse["calendar.jourtempo_tempo"]["events"] == []


@pytest.mark.freeze_time("2026-12-07T12:30:00+01:00")
async def test_calendrier_couleur_officielle_du_bloc(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Rouge annoncé pour le 8 dans le bloc « demain » (calendrier encore « inconnu ») : un jour rouge officiel."""
    tempo = {**NUIT_TEMPO, "demain": {"date": "2026-12-08", "code": "rouge", "libelle": "Rouge"},
             "calendrier": {**NUIT_TEMPO["calendrier"], "2026-12-08": "inconnu"}}
    pp = {**PP, "perime_apres": "2026-12-08T12:00:00+01:00", "calendrier": {"2026-12-08": "pp"}}
    _api(aioclient_mock, tempo=tempo, pp=pp)
    await _installer(hass)
    reponse = await hass.services.async_call(
        "calendar", "get_events",
        {"entity_id": ["calendar.jourtempo_tempo"],
         "start_date_time": "2026-12-08T07:00:00+01:00", "end_date_time": "2026-12-10T00:00:00+01:00"},
        blocking=True, return_response=True,
    )
    assert [e["summary"] for e in reponse["calendar.jourtempo_tempo"]["events"]] == ["Jour rouge Tempo"]


@pytest.mark.freeze_time("2026-12-07T12:30:00+01:00")
@pytest.mark.parametrize("bloc", [{"code": "rouge"}, {"date": None, "code": "rouge"}, {"date": "2026-02-30", "code": "rouge"}])
async def test_calendrier_bloc_sans_date_valable(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, bloc) -> None:
    """Un bloc « demain » sans date valable est ignoré : le calendrier garde ses autres jours."""
    _api(aioclient_mock, tempo={**NUIT_TEMPO, "demain": bloc})
    await _installer(hass)
    reponse = await hass.services.async_call(
        "calendar", "get_events",
        {"entity_id": ["calendar.jourtempo_tempo"],
         "start_date_time": "2026-12-01T00:00:00+01:00", "end_date_time": "2026-12-31T00:00:00+01:00"},
        blocking=True, return_response=True,
    )
    assert [e["start"] for e in reponse["calendar.jourtempo_tempo"]["events"]] == ["2026-12-07T06:00:00+01:00"]


@pytest.mark.freeze_time(MAINTENANT)
async def test_grille_absente(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Grille ou signaux PP injoignables : les couleurs marchent, le prix est inconnu, rien ne plante."""
    _api(aioclient_mock)
    aioclient_mock.clear_requests()
    aioclient_mock.get(URL_TEMPO, json=TEMPO)
    aioclient_mock.get(URL_EJP, json=EJP)
    aioclient_mock.get(URL_PP, status=500)
    aioclient_mock.get(URL_TARIFS, status=404)
    await _installer(hass, contrat="tempo", puissance=9)
    assert _etat(hass, "sensor.jourtempo_couleur_aujourdhui") == "blanc"
    assert _etat(hass, "sensor.jourtempo_prix_kwh") == "unknown"
    assert _etat(hass, "sensor.jourtempo_periode") == "blanc_hp"
    assert _etat(hass, "binary_sensor.jourtempo_apres_demain_rouge") == "unknown"


@pytest.mark.freeze_time(MAINTENANT)
async def test_grille_lue_toutes_les_6_heures(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    _api(aioclient_mock)
    await _installer(hass, contrat="tempo", puissance=9)
    for _ in range(4):
        freezer.tick(timedelta(minutes=16))
        async_fire_time_changed(hass, dt_util.utcnow())
        await hass.async_block_till_done(wait_background_tasks=True)
    urls = [str(c[1]) for c in aioclient_mock.mock_calls]
    assert urls.count(URL_TEMPO) >= 4
    assert urls.count(URL_TARIFS) == 1


@pytest.mark.freeze_time(MAINTENANT)
async def test_diagnostic(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    _api(aioclient_mock)
    entry = await _installer(hass, contrat="tempo", puissance=9)
    d = await async_get_config_entry_diagnostics(hass, entry)
    assert d["periode"] == "blanc_hp"
    assert d["api"]["tempo"]["demain"]["code"] == "rouge"


@pytest.mark.freeze_time(MAINTENANT)
@pytest.mark.parametrize(("contrat", "visible", "masque"), [
    ("tempo", "sensor.jourtempo_couleur_demain", "sensor.jourtempo_ejp_demain"),
    ("ejp", "sensor.jourtempo_ejp_demain", "sensor.jourtempo_couleur_demain"),
])
async def test_capteurs_utiles_au_contrat(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, contrat, visible, masque) -> None:
    """Nouvelle installation : les capteurs de l'autre option existent, désactivés."""
    _api(aioclient_mock)
    await _installer(hass, contrat=contrat, puissance=9)
    assert hass.states.get(visible) is not None
    assert hass.states.get(masque) is None
    assert er.async_get(hass).async_get(masque).disabled_by is er.RegistryEntryDisabler.INTEGRATION


@pytest.mark.freeze_time("2026-12-07T03:00:00+01:00")
async def test_couleurs_en_anglais(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Masquées au départ ; une fois activées, elles suivent le jour de la facture comme les autres."""
    _api(aioclient_mock, tempo=NUIT_TEMPO)
    entry = await _installer(hass)
    registre = er.async_get(hass)
    for cle in ("today", "tomorrow"):
        assert hass.states.get(f"sensor.jourtempo_color_{cle}") is None
        registre.async_update_entity(f"sensor.jourtempo_color_{cle}", disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _etat(hass, "sensor.jourtempo_color_today") == "blue"
    assert _etat(hass, "sensor.jourtempo_color_tomorrow") == "red"
