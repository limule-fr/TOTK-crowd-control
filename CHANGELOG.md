# Changelog

## 0.4.0
- **Version émulateur (Yuzu)** : `--target yuzu`, lanceurs `LANCER-YUZU-WINDOWS.bat` / `LANCER-YUZU-LINUX.sh`, guide `docs/YUZU.md`.
  Mémoire du jeu par le stub GDB (client RSP maison, sans dépendance), adresse de `main` retrouvée automatiquement,
  version 1.4.3 vérifiée par l'empreinte du code, cache du recompilateur invalidé après chaque patch, reprise automatique après
  un arrêt imprévu, bascule en mode « arrêt bref » si le stub ne répond pas pendant l'émulation.
- **Manette virtuelle** : uinput (Linux) et ViGEm via `vgamepad` (Windows), même grammaire de séquences que le sysmodule ;
  **relais de la vraie manette** (XInput / `/dev/input/js*`) fusionné avec les ordres des spectateurs ; protection contre la relecture
  de la manette virtuelle.
- **`check-emulator`** : diagnostic non destructif de toute la chaîne.
- Réglages « Émulateur » dans la fenêtre ; question du terminal « yuzu GDB stub port » ; `--simulate --target yuzu` (faux Yuzu intégré).
- La cible choisie en ligne de commande n'est pas mémorisée dans `config.json`.

## 0.3.0
- **Interface graphique intégrée** (tkinter, pas de navigateur) : tableau de bord, historique, récompenses, spectateurs, réglages, outils.
- **Questions au lancement** dans le terminal : adresse IP de la Switch, puis « disable unstable commands (recommended) [Y/N] ». Les réponses sont enregistrées dans `config.json` et proposées par défaut la fois suivante (`--yes` pour ne rien demander).
- **Historique des actions des spectateurs** (conservé dans `data/history.jsonl`, export CSV) avec bouton **Rembourser** : points rendus via Twitch et effet arrêté s'il est encore actif.
- **Fenêtre de remboursement** (`safety.refund_window_seconds`, 120 s par défaut) : Twitch ne permet de rembourser qu'une demande encore « en attente » ; passé ce délai (ou à la fermeture du programme), elle est validée.
- **Interrupteur général** du Crowd Control (conservé d'une session à l'autre) : désactivé = rien dans le jeu, file remboursée, récompenses masquées.
- **Activation/désactivation par récompense** et **blocage de spectateurs** : un spectateur bloqué ne déclenche plus rien, tout achat est remboursé automatiquement ; option pour annuler et rembourser ses actions en cours.
- **Commandes instables** : nouveau champ `unstable` dans `shared/effects.json` (20 effets) ; désactivées par défaut, refusées avec remboursement automatique.
- Limites par spectateur (délai entre deux effets, demandes en attente) et réglages modifiables en direct (adresse de la Switch, jeton, files d'attente, remboursement).
- Le pont tourne dans un thread séparé ; la page web (et l'overlay OBS) restent disponibles. `--no-gui` pour un lancement sans fenêtre.
- Corrections : fermeture bloquée 10 s en simulation, arrêt du pont idempotent.

## 0.2.3
- Ajout d'un logger C++ indépendant.
- Journaux horodatés avec niveaux DEBUG/INFO/WARN/ERROR/CRITICAL.
- Enregistrement des codes Result libnx.
- Breadcrumb persistant de dernière étape.
- Détection d'une session précédente non terminée proprement.
- Rotation simple current.log -> previous.log.
- Pas de montage/démontage SDMC implicite.
