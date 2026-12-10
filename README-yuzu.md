# TOTK Crowd Control : version Yuzu

Ce guide explique comment utiliser la version Yuzu de TOTK Crowd Control sur PC.

> **État expérimental :** la version 0.4.0 a été testée avec un faux Yuzu de développement, pas avec une installation réelle de Yuzu. La compatibilité réelle n'est donc pas garantie. Yuzu et ses forks peuvent aussi se comporter différemment.

## Avant de commencer

Il vous faut :

- un PC Windows ou Linux ;
- Yuzu installé et fonctionnel ;
- Tears of the Kingdom en version **1.4.3** ;
- une manette physique, si vous souhaitez jouer avec une manette ;
- le pack TOTK Crowd Control ;
- une chaîne Twitch affiliée ou partenaire pour utiliser les points de chaîne.

La version actuelle vise précisément TOTK 1.4.3. Une autre version du jeu peut être refusée automatiquement.

## 1. Préparer Yuzu

1. Ouvrez Yuzu.
2. Dans les paramètres, trouvez la section **Débogage**.
3. Activez **Enable GDB Stub** et réglez le port sur **6543**.
4. Redémarrez le jeu après avoir activé cette option.
5. Dans les paramètres de contrôles, choisissez la manette virtuelle **Xbox 360 Controller** comme périphérique du joueur 1.

L'activation du débogueur peut ralentir l'émulation. C'est attendu avec cette méthode.

## 2. Préparer la manette virtuelle

La version Yuzu utilise une manette virtuelle pour envoyer les commandes au jeu.

### Windows

- Installez le pilote **ViGEmBus**.
- Installez le composant Python `vgamepad` dans l'environnement utilisé par le projet.

### Linux

- Le périphérique `uinput` doit être activé.
- Votre compte utilisateur doit avoir les droits nécessaires pour accéder à `/dev/uinput`.
- La première manette Linux (`/dev/input/js*`) est utilisée comme manette physique à relayer.

Ces éléments doivent être installés avant le lancement. Si vous avez reçu un pack déjà préparé, utilisez les instructions qui l'accompagnent.

## 3. Démarrer le programme

Lancez Yuzu et démarrez Tears of the Kingdom, puis :

- **Windows :** double-cliquez sur `LANCER-YUZU-WINDOWS.bat`.
- **Linux :** lancez `./LANCER-YUZU-LINUX.sh` depuis le dossier du projet.

Le programme demande le port du débogueur GDB. Sauf configuration différente, utilisez `6543`.

Il demande également si les commandes instables doivent être désactivées. Répondez **Y** : c'est le réglage recommandé.

## 4. Vérifier la connexion avant de jouer

Avant d'activer les récompenses Twitch, vérifiez que le programme détecte :

- la connexion à Yuzu ;
- Tears of the Kingdom ;
- la version 1.4.3 ;
- la mémoire du jeu ;
- la manette virtuelle.

La commande de diagnostic est :

```bash
python -m totk_cc check-emulator
```

Elle doit être lancée depuis le dossier du projet avec l'environnement Python du projet. Sous Windows, le lanceur Yuzu peut également recevoir `check-emulator` en argument.

Si une vérification échoue, ne lancez pas les récompenses. Conservez le résultat du diagnostic pour le transmettre à la personne qui maintient le projet.

## 5. Utiliser Twitch

Une fois Yuzu reconnu, l'utilisation de Twitch et de l'interface de pilotage est similaire à la version Switch :

1. Autorisez Twitch lorsque le programme le demande.
2. Vérifiez que le jeu est reconnu et que la manette fonctionne.
3. Testez les effets un par un.
4. Activez uniquement les récompenses que vous avez validées.
5. Synchronisez les récompenses Twitch depuis l'interface.

Pendant le stream, utilisez l'interrupteur général pour mettre les effets en pause et l'historique pour suivre les demandes.

## Problèmes fréquents

- **Yuzu reste bloqué au démarrage du jeu :** le jeu peut attendre la connexion du débogueur. Lancez le pont PC après avoir démarré le programme Crowd Control.
- **Yuzu n'est pas détecté :** vérifiez que le GDB Stub est activé, que le port est `6543` et que le jeu a été redémarré.
- **Le jeu est refusé :** vérifiez la version 1.4.3.
- **Les boutons ne correspondent pas :** vérifiez le profil de manette Yuzu et le réglage de disposition des boutons dans Crowd Control.
- **Le jeu ralentit :** le débogueur peut désactiver l'accès mémoire rapide de Yuzu. Une baisse de performances est possible.
- **La manette ne répond plus :** vérifiez que Yuzu utilise la manette virtuelle Xbox 360 comme périphérique du joueur 1.

Si le programme ou l'émulateur se comporte de façon inattendue, désactivez Crowd Control et arrêtez les tests. La compatibilité avec un vrai Yuzu reste à confirmer.
