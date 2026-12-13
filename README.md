# Jour Tempo pour Home Assistant

**Tempo, EJP, heures creuses ou Base : la couleur, le prix du kWh en direct et les jours chers annoncés à l'avance.** Sans compte RTE, sans clé, sans inscription.

[![Ouvrir dans HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=jourtempo&repository=ha-jourtempo&category=integration)

- **Le prix du kWh en ce moment**, en euros TTC, prêt pour le tableau de bord Énergie. Il change à la minute, et la grille du Tarif Bleu d'EDF se met à jour seule.
- **Les jours rouges jusqu'à deux jours avant** : RTE peut signaler un jour rouge dès l'avant-veille à midi, avant la couleur officielle.
- **Le jour de la facture** : Tempo va de 6 h à 6 h, la pointe EJP de 7 h à 1 h. Les capteurs basculent à l'heure pile.
- **Jamais une valeur devinée** : si la source tombe en panne, les capteurs passent à « inconnu » au lieu de garder une ancienne couleur.
- **Trois réglages en un clic** : chauffe-eau, voiture, chauffage.

## Installation

1. Depuis Home Assistant 2026.11, ouvrez le **Marketplace** (sur une version plus ancienne : **HACS**), cherchez **Jour Tempo**, cliquez **Télécharger**, puis redémarrez Home Assistant.
2. **Paramètres**, **Appareils et services**, **Ajouter une intégration**, **Jour Tempo**.
3. Choisissez votre contrat pour avoir le prix, ou gardez « Couleurs seulement ».

[![Ajouter l'intégration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=jourtempo)

Déjà installé ? Rien ne change. Pour ajouter le prix : **Paramètres**, **Appareils et services**, **Jour Tempo**, **Configurer**.

> Jour Tempo n'apparaît pas dans la liste ? Rechargez la liste (menu ⋮, **Recharger**) ou ajoutez `https://github.com/jourtempo/ha-jourtempo` dans **Dépôts personnalisés**, catégorie **Intégration**.

## Le coût dans le tableau de bord Énergie

**Paramètres**, **Tableaux de bord**, **Énergie**, **Réseau électrique** : modifiez votre consommation, choisissez **Utiliser une entité avec le prix actuel**, puis `sensor.jourtempo_prix_kwh`. Home Assistant calcule ensuite le coût heure par heure.

Offre de marché, en Base ou en heures creuses ? Saisissez les prix de votre facture à la configuration : ils remplacent ceux du Tarif Bleu.

## Réglages en un clic

| Modèle | Ce qu'il fait | |
| --- | --- | --- |
| Alerte la veille | prévient votre téléphone dès qu'un jour rouge ou EJP est annoncé | [![Importer](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fjourtempo%2Fha-jourtempo%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fjourtempo%2Fnotify_tomorrow_red.yaml) |
| Chauffe-eau | chauffe aux heures creuses, jamais au prix fort, avec une marche forcée | [![Importer](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fjourtempo%2Fha-jourtempo%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fjourtempo%2Fchauffe_eau.yaml) |
| Voiture | recharge quand le kWh passe sous votre prix maximum | [![Importer](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fjourtempo%2Fha-jourtempo%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fjourtempo%2Frecharge_voiture.yaml) |
| Chauffage | préchauffe un peu avant un jour rouge, baisse la consigne au prix fort | [![Importer](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fjourtempo%2Fha-jourtempo%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fjourtempo%2Fchauffage.yaml) |

## Entités

### Toujours présentes

| Entité | Valeurs |
| --- | --- |
| `sensor.jourtempo_couleur_aujourdhui` | `bleu`, `blanc`, `rouge` |
| `sensor.jourtempo_couleur_demain` | idem ; inconnu avant l'annonce de RTE, en fin de matinée |
| `binary_sensor.jourtempo_demain_rouge` | allumé si demain est rouge, d'après la couleur officielle ou le signal de RTE (attribut `source`) |
| `binary_sensor.jourtempo_apres_demain_rouge` | allumé si RTE a déjà signalé un jour rouge dans deux jours ; inconnu sinon |
| `sensor.jourtempo_jours_restants_bleu`, `_blanc`, `_rouge` | jours restants dans la saison |
| `sensor.jourtempo_ejp_aujourdhui`, `sensor.jourtempo_ejp_demain` | `ejp`, `normal`, `non_verifie` (pas encore publié par EDF), `hors_saison` |
| `sensor.jourtempo_ejp_jours_restants` | jours EJP restants, sur 22 |
| `calendar.jourtempo_tempo`, `calendar.jourtempo_ejp` | jours blancs et rouges, jours EJP, aux heures de la facture |

Masquées au départ : `sensor.jourtempo_color_today` et `sensor.jourtempo_color_tomorrow` donnent `blue`, `white` ou `red`, pour les cartes de tableau de bord qui attendent l'anglais. Pour les afficher : page de l'intégration, entité désactivée, **Activer**.

### Avec un contrat

| Entité | Contrats | Valeurs |
| --- | --- | --- |
| `sensor.jourtempo_prix_kwh` | tous | prix TTC du kWh en ce moment ; attributs `prochain_prix`, `prochain_changement`, `grille_du` |
| `sensor.jourtempo_abonnement` | tous | abonnement TTC par mois |
| `sensor.jourtempo_periode` | Tempo, EJP, heures creuses | par exemple `rouge_hp`, `hc`, `ejp_pointe` |
| `sensor.jourtempo_prochain_changement` | Tempo, EJP, heures creuses | date et heure du prochain changement de prix |
| `binary_sensor.jourtempo_heures_creuses` | Tempo, heures creuses | allumé en heures creuses |
| `binary_sensor.jourtempo_prix_fort` | Tempo, EJP | allumé de 6 h à 22 h un jour rouge, de 7 h à 1 h un jour EJP |

**Heures creuses** : écrivez-les comme sur votre facture, par exemple `22:30-6:30` ou `1h-7h et 12h30-14h30`. Si votre contrat change d'horaires l'été, un second champ couvre avril à octobre.

## Exemple : couper un appareil au prix fort

```yaml
alias: Sèche-linge coupé au prix fort
triggers:
  - trigger: state
    entity_id: binary_sensor.jourtempo_prix_fort
    to: "on"
actions:
  - action: switch.turn_off
    target:
      entity_id: switch.seche_linge
```

## Questions fréquentes

**Faut-il un compte RTE ou une clé ?** Non. L'[API de Jour Tempo](https://jourtempo.fr/api/) est publique et gratuite. L'intégration n'envoie aucune donnée sur votre maison : votre contrat reste dans Home Assistant.

**D'où viennent les données ?** Couleurs Tempo et jours de pointe PP : RTE. Jours EJP et grille de prix : EDF. Depuis le 1er novembre 2026, RTE tire les jours rouges avec les jours PP : un jour PP signalé à l'avance annonce un jour rouge. Seule exception, très rare : une alerte Ecowatt tombée après 10 h 30 la veille peut imposer un jour PP sans jour rouge. La couleur officielle passe donc toujours avant le signal.

**La grille change quand ?** En général le 1er février et le 1er août. Si la date de révision est passée sans que nous l'ayons relue, l'attribut `grille_a_verifier` du prix passe à `true`.

**Un problème ?** Ouvrez un [ticket](https://github.com/jourtempo/ha-jourtempo/issues) avec le diagnostic : page de l'intégration, menu ⋮, **Télécharger les diagnostics**. Il ne contient que votre contrat et les dernières réponses de l'API.

**Ce projet est-il lié à EDF ou à RTE ?** Non. Jour Tempo est un service indépendant ; seule la facture de votre fournisseur fait foi.

## English

French electricity tariffs for Home Assistant: live price per kWh, EDF Tempo colours, EJP days, off-peak hours. No key, no account. Red days can be known up to two days ahead. The interface is available in English.

## Licence

MIT. Données : RTE et EDF, diffusées par [Jour Tempo](https://jourtempo.fr/).
