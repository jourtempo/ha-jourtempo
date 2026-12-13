"""Configuration par l'interface : un clic, sans clé ni compte. Le contrat est facultatif, il ajoute le prix du kWh."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from .const import (
    CONF_CONTRAT,
    CONF_PLAGES,
    CONF_PLAGES_ETE,
    CONF_PRIX_BASE,
    CONF_PRIX_HC,
    CONF_PRIX_HP,
    CONF_PUISSANCE,
    DOMAIN,
    NAME,
    URL_TEMPO,
)
from .coordinator import JourTempoErreur, lire_json
from .tarif import CONTRATS, PUISSANCES, SANS_CONTRAT, PlagesInvalides, lire_plages

_PRIX = NumberSelector(NumberSelectorConfig(min=0, max=2, step="any", unit_of_measurement="€/kWh", mode=NumberSelectorMode.BOX))


def _schema_contrat(actuel: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_CONTRAT, default=actuel.get(CONF_CONTRAT, SANS_CONTRAT)): SelectSelector(
                SelectSelectorConfig(options=CONTRATS, translation_key="contrat", mode=SelectSelectorMode.LIST)
            ),
            vol.Required(CONF_PUISSANCE, default=str(actuel.get(CONF_PUISSANCE, 6))): SelectSelector(
                SelectSelectorConfig(
                    options=[{"value": str(p), "label": f"{p} kVA"} for p in PUISSANCES], mode=SelectSelectorMode.DROPDOWN
                )
            ),
        }
    )


def _facultatif(cle: str, actuel: dict[str, Any]) -> vol.Optional:
    """Champ vide tant que rien n'a été saisi, et que l'on peut vider."""
    return vol.Optional(cle, description={"suggested_value": actuel.get(cle)})


class _Etapes:
    """Étapes communes à l'ajout et à la modification."""

    _saisie: dict[str, Any]
    _actuel: dict[str, Any]

    def _finir(self) -> ConfigFlowResult:
        raise NotImplementedError

    async def _apres_contrat(self, saisie: dict[str, Any]) -> ConfigFlowResult:
        self._saisie = {CONF_CONTRAT: saisie[CONF_CONTRAT], CONF_PUISSANCE: int(saisie[CONF_PUISSANCE])}
        if saisie[CONF_CONTRAT] == "hc":
            return await self.async_step_hc()
        if saisie[CONF_CONTRAT] == "base":
            return await self.async_step_base()
        return self._finir()

    async def async_step_hc(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Heures creuses du compteur, et prix de la facture si ce n'est pas le tarif réglementé."""
        erreurs: dict[str, str] = {}
        if user_input is not None:
            for champ in (CONF_PLAGES, CONF_PLAGES_ETE):
                try:
                    plages = lire_plages(user_input.get(champ))
                except PlagesInvalides:
                    erreurs[champ] = "plages_invalides"
                else:
                    if champ == CONF_PLAGES and not plages:
                        erreurs[champ] = "plages_vides"
            if bool(user_input.get(CONF_PRIX_HP)) != bool(user_input.get(CONF_PRIX_HC)):
                erreurs["base"] = "deux_prix"
            if not erreurs:
                self._saisie |= {c: v for c, v in user_input.items() if v not in (None, "")}
                return self._finir()
        actuel = user_input if user_input is not None else self._actuel
        return self.async_show_form(
            step_id="hc",
            errors=erreurs,
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PLAGES, default=actuel.get(CONF_PLAGES, "22:00-06:00")): TextSelector(),
                    _facultatif(CONF_PLAGES_ETE, actuel): TextSelector(),
                    _facultatif(CONF_PRIX_HP, actuel): _PRIX,
                    _facultatif(CONF_PRIX_HC, actuel): _PRIX,
                }
            ),
        )

    async def async_step_base(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Prix de la facture, si ce n'est pas le tarif réglementé."""
        if user_input is not None:
            self._saisie |= {c: v for c, v in user_input.items() if v}
            return self._finir()
        return self.async_show_form(
            step_id="base", data_schema=vol.Schema({_facultatif(CONF_PRIX_BASE, self._actuel): _PRIX})
        )


class JourTempoConfigFlow(_Etapes, ConfigFlow, domain=DOMAIN):
    """Ajout de Jour Tempo."""

    VERSION = 1

    def __init__(self) -> None:
        self._saisie = {}
        self._actuel = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> JourTempoOptionsFlow:
        return JourTempoOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()

        erreurs: dict[str, str] = {}
        if user_input is not None:
            try:
                await lire_json(async_get_clientsession(self.hass), URL_TEMPO)
            except JourTempoErreur:
                erreurs["base"] = "cannot_connect"
            else:
                return await self._apres_contrat(user_input)

        return self.async_show_form(step_id="user", errors=erreurs, data_schema=_schema_contrat(user_input or {}))

    def _finir(self) -> ConfigFlowResult:
        return self.async_create_entry(title=NAME, data={}, options=self._saisie)


class JourTempoOptionsFlow(_Etapes, OptionsFlow):
    """Modification du contrat."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        self._actuel = dict(self.config_entry.options)
        if user_input is not None:
            return await self._apres_contrat(user_input)
        return self.async_show_form(step_id="init", data_schema=_schema_contrat(self._actuel))

    def _finir(self) -> ConfigFlowResult:
        return self.async_create_entry(data=self._saisie)
