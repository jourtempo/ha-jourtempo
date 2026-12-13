"""Tests : config flow, capteurs, péremption, panne."""

from datetime import timedelta
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
import pytest

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util

from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.jourtempo.const import DOMAIN, URL_EJP, URL_TEMPO, USER_AGENT
from custom_components.jourtempo.coordinator import jour_facture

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


def _api(aioclient_mock: AiohttpClientMocker, tempo=TEMPO, ejp=EJP) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.get(URL_TEMPO, json=tempo)
    aioclient_mock.get(URL_EJP, json=ejp)


async def _installer(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Jour Tempo", data={}, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.mark.freeze_time(MAINTENANT)
async def test_config_flow(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    _api(aioclient_mock)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Jour Tempo"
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
    aioclient_mock.get(URL_TEMPO, status=500)
    aioclient_mock.get(URL_EJP, status=500)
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
    aioclient_mock.get(URL_TEMPO, status=500)
    aioclient_mock.get(URL_EJP, status=500)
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
