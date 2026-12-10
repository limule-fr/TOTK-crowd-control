# Version émulateur : Yuzu (0.4.0)

> **État honnête** : tout ce qui suit a été testé contre un **faux Yuzu** écrit d'après la description publique du stub GDB de
> Yuzu. Aucune vraie copie de Yuzu n'a pu être essayée. La commande `check-emulator` (ci-dessous) vérifie, sans rien modifier, ce
> qui marche chez vous et me dit précisément ce qui diffère.

## Comment ça marche
* **Mémoire du jeu** : par le **stub GDB** de Yuzu (le réglage « Enable GDB Stub »). Le pont s'y connecte comme un débogueur, lit
  et écrit la mémoire du jeu, et retrouve tout seul l'adresse du module `main`. C'est le même catalogue d'effets que sur Switch.
* **Boutons** : une **manette virtuelle** (Linux : uinput ; Windows : ViGEm) que Yuzu voit comme une manette Xbox 360.
* **Version du jeu** : pas de build id dans un émulateur. À la place, le pont relit une douzaine d'instructions du catalogue à leur
  adresse : si elles ne correspondent pas à la **1.4.3**, rien n'est écrit. Chaque patch relit aussi les octets d'origine avant d'écrire.

## Installation
1. **Yuzu** : activer « Enable GDB Stub » dans les réglages (partie Débogage), port **6543**. Redémarrer le jeu.
   Conséquences à connaître : le jeu **attend le débogueur** au démarrage (le pont le relance dès qu'il se connecte), et Yuzu
   désactive alors son accès mémoire rapide (« fastmem »), donc l'émulation peut être plus lente.
2. **Manette virtuelle**
   * **Windows** : installer le pilote **ViGEmBus**, puis `pip install vgamepad`.
   * **Linux** : `sudo modprobe uinput`, puis donner l'accès à `/dev/uinput` (règle udev `KERNEL=="uinput", GROUP="input", MODE="0660"`,
     votre utilisateur dans le groupe `input`, se reconnecter).
   * Dans Yuzu (Contrôles, joueur 1), choisir la manette virtuelle (« Xbox 360 Controller ») comme **seul** périphérique.
3. **Votre vraie manette** : Yuzu ne sait pas lire deux périphériques pour un même bouton. Le pont **relaie donc votre manette** dans
   la manette virtuelle (case « Relayer ma vraie manette »). Windows : première manette XInput ; Linux : première `/dev/input/js*`
   (disposition du pilote xpad). La manette virtuelle n'est jamais relayée à elle-même.
4. Lancer **`LANCER-YUZU-WINDOWS.bat`** (ou `./LANCER-YUZU-LINUX.sh`). Le terminal demande le port du stub GDB puis
   « disable unstable commands (recommended) [Y/N] », comme pour la console.

## Vérifier avant de jouer : `python -m totk_cc check-emulator`
(avec `PYTHONPATH=bridge`, ou `LANCER-YUZU-WINDOWS.bat check-emulator`). Il contrôle, sans rien écrire dans le jeu :
la connexion, la sortie brute de `monitor get info`, le programme chargé, l'adresse de `main`, l'empreinte du code, la vitesse de
lecture, la prise en charge des points d'arrêt (utilisés pour vider le cache du recompilateur) et la manette virtuelle.
**Collez-moi sa sortie si une ligne est en échec.**

## Disposition des boutons
`pad_layout` : `position` (défaut) présente le A de la Switch comme le bouton de droite d'une manette Xbox (ordre physique),
`label` garde les lettres. Si « Appuie sur X (saut) » déclenche autre chose que le saut, changez-la dans Réglages (effective au
prochain lancement) ou dans le profil de manette de Yuzu.

## Points à surveiller (non vérifiables ici)
* **Format de `monitor get info`** : lu de façon tolérante ; sinon le module `main` est cherché par son empreinte.
* **Mémoire pendant l'émulation** : si le stub ne répond pas quand le jeu tourne, le pont bascule seul en mode « arrêt bref à
  chaque opération » (visible dans `check-emulator`).
* **Patchs de code** : un recompilateur dynamique garde le code en cache. Après chaque écriture, le pont pose puis retire un point
  d'arrêt logiciel au même endroit pour forcer l'invalidation, puis relit pour vérifier. Si un effet « ne fait rien », décochez
  « Vider le cache » pour comparer, et envoyez-moi la sortie de `check-emulator`.
* **Pas de filet côté émulateur** : sur la console, le sysmodule restaure seul les patchs si le PC disparaît. Ici, c'est le pont qui
  restaure (arrêt normal, arrêt d'urgence, redémarrage). Si le pont plante en plein effet, relancez-le : il remet le jeu en ordre.
* **Arrêts du jeu** : une exception du jeu arrête l'émulation ; le pont la relance (3 fois en 10 s au plus, puis il signale le problème).
* Yuzu n'est plus développé ; ses forks peuvent différer. Le jeu doit être la **1.4.3 exactement**.
