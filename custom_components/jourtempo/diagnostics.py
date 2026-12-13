"""Diagnostic à joindre à un signalement. Ne contient aucune donnée personnelle."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import JourTempoConfigEntry


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: JourTempoConfigEntry) -> dict[str, Any]:
    coordinator = entry.runtime_data
    resume = {}
    for nom in ("tempo", "ejp", "pp", "tarifs"):
        fichier = getattr(coordinator.data, nom) or {}
        resume[nom] = {
            c: fichier.get(c)
            for c in ("collecte_le", "verifie_le", "perime_apres", "hier", "aujourdhui", "demain", "applicable_le", "a_verifier")
            if c in fichier
        }
    bascule = coordinator.prochaine_bascule()
    return {
        "options": dict(entry.options),
        "heure_paris": coordinator.horloge().isoformat(timespec="seconds"),
        "periode": coordinator.periode_a(coordinator.horloge()),
        "prochain_changement": bascule.isoformat() if bascule else None,
        "derniere_lecture_reussie": coordinator.last_update_success,
        "api": resume,
    }
