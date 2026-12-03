# Compatibilité

| Élément | Cible | État |
|---|---|---|
| TOTK | **1.4.3** (sortie le 17 février 2026, dernière version trouvée) | build ID `277178B7DBA1B6D4…` attendu, vérifié à chaque connexion |
| Title ID | `0100F2C0115B6000` | vérifié à chaque connexion |
| Switch | Switch 1 sous Atmosphère + sysmodule TOTK Crowd Control (ou sys-botbase) | non testé |
| libnx | 4.x (devkitA64 récent) | non compilé ici |
| HOS / Atmosphère | à renseigner (le projet indiquait HOS 23.0.1) | non vérifié |
| PC | Windows et Linux, Python ≥ 3.11, bibliothèque standard | testé sous Linux (simulation) |
| Émulateur | hors périmètre de la v0.1 | les forks de Yuzu sont instables (retraits DMCA) |

La v0.0.1 indiquait 1.4.2 : corrigé. **Ne jamais réutiliser un offset d'une autre version.**
Pour une nouvelle mise à jour du jeu : nouveau `build_id_prefix`, nouvelle liste d'offsets, nouvelle validation.
