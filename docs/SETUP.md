# Installation

## 1. Console
1. Vérifier la version du jeu : **1.4.3**. Jouer hors ligne.
2. **Option recommandée : sysmodule TOTK Crowd Control** (port 6500). Le compiler et l'installer : `switch/sysmodule/README.md`.
   Dans `bridge/config.json` : `"port": 6500, "mode": "native"` et le même `"token"` que `make CC_TOKEN=...`.
3. **Option de repli : sys-botbase** (dépôt olliz0r/sys-botbase, port 6000) : `"port": 6000, "mode": "botbase"`.
   Il n'a ni expiration automatique des patchs, ni filtre de gravité embarqué, ni jeton.
4. Noter l'IP de la Switch (Paramètres > Internet). Console et PC sur le même réseau local.
5. Désactiver les cheats Atmosphère de TOTK : un patch déjà actif fait échouer le contrôle d'octets (volontairement).

## 2. Twitch
1. Il faut être Affilié ou Partenaire (points de chaîne).
2. Créer une application sur https://dev.twitch.tv/console : type de client **Public**, URL de redirection `http://localhost`.
3. Copier le Client ID dans `bridge/config.json` (modèle : `config.example.json`), ainsi que l'IP de la Switch.
4. Au premier lancement, le pont affiche une adresse et un code : autorisez-le avec le compte du **streamer**
   (permissions : gérer les récompenses, lire le chat).

## 3. Lancer
`cd bridge && python3 -m totk_cc` (Python 3.11 ou plus) puis ouvrir http://127.0.0.1:8080.
Overlay pour OBS (source navigateur) : http://127.0.0.1:8080/overlay

## 4. Valider chaque effet (obligatoire)
1. Panneau **Calibration** : démarrez la lecture, sautez et tombez dans le jeu. La valeur doit être > 0 en montée et
   < 0 en chute. Sinon, ne validez pas les effets de gravité et signalez-le.
2. Cliquez **Tester** sur chaque effet, observez le jeu, cochez **Validé**. Les boutons sont les plus sûrs pour commencer.
3. Cliquez **Synchroniser les récompenses Twitch** : seules les récompenses activées et validées sont créées
   (préfixe `[TOTK]`, sans file d'attente automatique, pour pouvoir rembourser).

## Dépannage
* « octets inattendus à main+0x… » : mauvaise version du jeu, ou autre cheat/mod actif. Ne pas forcer.
* « Jeu non reconnu » : le build ID lu doit commencer par `277178B7DBA1B6D4`.
* Un bouton « ne fait rien » : si une manette physique est connectée, tester avec elle débranchée (deux sources pour le
  même joueur). Le sysmodule crée sa propre manette virtuelle (Pro Controller) au premier ordre.
* « n'est pas le sysmodule TOTK Crowd Control » : mauvais port ou mode (6000 = sys-botbase = `"mode": "botbase"`).
* « authentification requise » : le jeton de `config.json` diffère de celui compilé dans le sysmodule.
