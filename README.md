# Sysmodule Switch (v0.2.2)

Petit service Atmosphère qui écoute sur le **port TCP 6500** et exécute les ordres du pont PC :
lecture/écriture de la mémoire du jeu, patchs de code annulables, filtres de gravité, manette virtuelle.
Il remplace sys-botbase (qui reste utilisable : voir `docs/SETUP.md`).

## Ce que fait le code
| Fichier | Rôle |
|---|---|
| `source/protocol.hpp` | Tout le protocole, le journal de patchs, la manette, les filtres. Sans libnx : **testé sur PC** |
| `source/backend_switch.hpp` | Backend réel : `dmnt:cht` (mémoire du jeu), `hid:dbg` (manette virtuelle) |
| `source/dmntcht_compat.cpp/.hpp` | Client IPC libnx minimal vers le service Atmosphère `dmnt:cht` |
| `source/main.cpp` | Point d'entrée du sysmodule : réseau, boucle principale |
| `npdm.json` | Droits du module (services, appels système) |
| `host/` | Tests sur PC (noyau + faux backend) |

Sécurités embarquées : tout patch est journalisé (octets d'origine) et **restauré tout seul** à l'échéance (`ttl`),
à l'arrêt du jeu, ou 30 s après la perte du PC ; les boutons bloqués sont relâchés après 20 s ; les écritures sont
limitées à la mémoire du jeu ; le code ne se modifie que par `pokeMain` (annulable) ; jeton optionnel contre les
accès du réseau local.

## Compiler
1. Installer **devkitPro** (devkitA64, libnx, switch-tools) : https://devkitpro.org/wiki/Getting_Started
2. Dans le terminal devkitPro (MSYS2 sous Windows, `DEVKITPRO` y est déjà défini) :
   ```
   cd switch/sysmodule
   make CC_TOKEN=unmotdepasse        # CC_TOKEN est facultatif mais recommandé
   ```
   Résultat : `totk_crowd_control.elf`, `.nso` et `.npdm`. La génération de `exefs.nsp` n’est pas automatisée dans cette version : elle dépend de l’outil de packaging et de la structure ExeFS attendue par ton installation Atmosphère. `make clean` pour recommencer.
3. Recopier le même jeton dans `bridge/config.json` (`"switch": { "token": "unmotdepasse" }`).

Le client `dmnt:cht` est maintenant implémenté en IPC libnx localement (`dmntcht_compat.cpp`) : il ne dépend plus de déclarations fictives de libnx. Les champs de métadonnées suivent l’interface Atmosphère actuelle (`address_space_extents`). Le backend HID utilise les API HDLS de libnx.

**Limite de validation :** cette archive a été testée côté hôte, mais pas compilée avec ton installation devkitPro réelle. La compilation Switch doit être validée sur la console de développement avant toute installation.

## Installation (après validation devkitPro)

**Ne copie rien sur la carte SD avant d'avoir réussi la compilation réelle et vérifié les binaires.** Le packaging `exefs.nsp` (étape 8 du plan de correction) n'est pas produit par ce Makefile.

Pour tester la variante ExeFS en fichiers séparés, une fois la compilation validée :
1. Créer `atmosphere/contents/010000000000CC00/exefs/`.
2. Copier `totk_crowd_control.nso` dans ce dossier sous le nom `main`.
3. Copier `totk_crowd_control.npdm` dans ce dossier sous le nom `main.npdm`.
4. Créer `atmosphere/contents/010000000000CC00/flags/boot2.flag` (fichier vide) pour le démarrage automatique.
5. Redémarrer la console et vérifier les logs avant de connecter le pont PC.

Ne mélange pas cette variante avec un ancien `exefs.nsp` : retire l'ancien packaging de ce dossier pendant le test.

## Tester sur PC (sans console)
```
cd switch/sysmodule/host
g++ -std=c++17 -O1 -g -fsanitize=address,undefined test_core.cpp -o test_core && ./test_core
```
et, à la racine du projet, `python3 -m unittest discover -s tests` (le test croisé pilote ce même noyau C++ avec le
vrai client Python).

## Protocole (lignes terminées par `\r\n`)
`hello [jeton]` active les accusés « OK » / « ERR message ». Lecture : `getTitleID`, `getBuildID`, `getMainNsoBase`,
`getStatus`, `peekMain off n`, `peekAbsolute addr n`, `pointerAll off...`. Écriture : `pokeMain off hex [ttl_ms]`,
`pokeAbsolute addr hex`, `restoreAll`. Manette : `click B`, `press B`, `release B`, `setStick LEFT|RIGHT x y`,
`clickSeq A,W250,+X,-X,%0,32767,W2000,%0,0`, `clickCancel`. Gravité : `filterStart id ttl hz min max spos sneg off...`,
`filterStop id`, `filterStopAll`, `filterStatus`. Sans `hello`, le module se comporte comme sys-botbase (pas d'accusé).
# TOTK-crowd-control
