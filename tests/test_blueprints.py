"""Les modèles d'automatisation, joués dans Home Assistant avec l'intégration."""

from pathlib import Path

import pytest
from homeassistant.components import automation
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    async_mock_service,
)

from tests.test_jourtempo import NUIT_TEMPO, _api, _avancer, _installer

DOSSIER = Path(__file__).resolve().parents[1] / "blueprints" / "automation" / "jourtempo"


async def _modele(hass: HomeAssistant, nom: str, entrees: dict) -> None:
    cible = Path(hass.config.path("blueprints/automation/jourtempo"))

    def copier():
        cible.mkdir(parents=True, exist_ok=True)
        (cible / nom).write_text((DOSSIER / nom).read_text(encoding="utf-8"), encoding="utf-8")

    await hass.async_add_executor_job(copier)
    assert await async_setup_component(
        hass, automation.DOMAIN, {"automation": {"alias": "essai", "use_blueprint": {"path": f"jourtempo/{nom}", "input": entrees}}}
    )
    await hass.async_block_till_done()
    etat = hass.states.get("automation.essai")
    assert etat is not None and etat.state == "on", etat


@pytest.fixture(autouse=True)
async def _interrupteurs(hass: HomeAssistant, tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    await async_setup_component(hass, "homeassistant", {})


@pytest.mark.freeze_time("2026-12-07T05:58:00+01:00")
async def test_chauffe_eau(hass, aioclient_mock, freezer) -> None:
    _api(aioclient_mock, tempo=NUIT_TEMPO)
    await _installer(hass, contrat="tempo", puissance=9)
    on, off = (async_mock_service(hass, "homeassistant", f"turn_{x}") for x in ("on", "off"))
    await _modele(hass, "chauffe_eau.yaml", {"chauffe_eau": "switch.ballon"})
    await _avancer(hass, freezer, "2026-12-07T06:00:00+01:00")
    assert len(off) == 1 and off[0].data["entity_id"] == ["switch.ballon"]
    assert not on
    await _avancer(hass, freezer, "2026-12-07T22:00:00+01:00")
    assert len(on) == 1


@pytest.mark.freeze_time("2026-12-07T05:58:00+01:00")
async def test_chauffe_eau_force(hass, aioclient_mock, freezer) -> None:
    _api(aioclient_mock, tempo=NUIT_TEMPO)
    await _installer(hass, contrat="tempo", puissance=9)
    hass.states.async_set("input_boolean.invites", "on")
    on, off = (async_mock_service(hass, "homeassistant", f"turn_{x}") for x in ("on", "off"))
    await _modele(hass, "chauffe_eau.yaml", {"chauffe_eau": "switch.ballon", "marche_forcee": "input_boolean.invites"})
    await _avancer(hass, freezer, "2026-12-07T06:00:00+01:00")
    assert not off and len(on) == 1


@pytest.mark.freeze_time("2026-12-07T05:58:00+01:00")
async def test_recharge_voiture(hass, aioclient_mock, freezer) -> None:
    _api(aioclient_mock, tempo=NUIT_TEMPO)
    await _installer(hass, contrat="tempo", puissance=9)
    on, off = (async_mock_service(hass, "homeassistant", f"turn_{x}") for x in ("on", "off"))
    await _modele(hass, "recharge_voiture.yaml", {"recharge": "switch.borne", "prix_max": 0.16})
    await _avancer(hass, freezer, "2026-12-07T06:00:00+01:00")
    assert len(off) == 1
    await _avancer(hass, freezer, "2026-12-07T22:00:00+01:00")  # rouge creux : 0,1615 €, encore au-dessus
    assert len(off) == 2 and not on


@pytest.mark.freeze_time("2026-12-07T03:30:00+01:00")
async def test_chauffage(hass, aioclient_mock, freezer) -> None:
    _api(aioclient_mock, tempo=NUIT_TEMPO)
    await _installer(hass, contrat="tempo", puissance=9)
    consignes = async_mock_service(hass, "climate", "set_temperature")
    await _modele(hass, "chauffage.yaml", {"thermostats": ["climate.salon"]})
    await _avancer(hass, freezer, "2026-12-07T04:01:00+01:00")  # deux heures avant 6 h
    assert [c.data["temperature"] for c in consignes] == [20]
    await _avancer(hass, freezer, "2026-12-07T06:00:00+01:00")
    assert [c.data["temperature"] for c in consignes] == [20, 17]
    await _avancer(hass, freezer, "2026-12-07T22:00:00+01:00")
    assert [c.data["temperature"] for c in consignes] == [20, 17, 19]
