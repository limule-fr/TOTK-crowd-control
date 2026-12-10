# TOTK Crowd Control : version Nintendo Switch

Ce guide explique comment préparer et lancer TOTK Crowd Control sur une Nintendo Switch. Il s'adresse aux streamers : pas besoin de connaître le fonctionnement interne du projet.

## Avant de commencer

Il vous faut :

- une Nintendo Switch compatible avec Atmosphère et les homebrews ;
- **The Legend of Zelda: Tears of the Kingdom en version 1.4.3** ;
- un PC Windows ou Linux connecté au même réseau local que la Switch ;
- une chaîne Twitch affiliée ou partenaire, pour utiliser les points de chaîne ;
- le pack TOTK Crowd Control préparé et configuré pour votre console.

> **Attention :** le projet est encore expérimental. La compatibilité avec une vraie Switch n'a pas encore été confirmée par des essais complets. Faites une sauvegarde de vos données avant tout test et n'utilisez pas ce système sur une sauvegarde à laquelle vous tenez.

## 1. Préparer la Switch

1. Éteignez la console.
2. Insérez sa carte microSD dans votre PC.
3. Copiez le dossier `Atmosphere` fourni avec le pack à la racine de la carte microSD. Si le système vous demande de fusionner les dossiers, choisissez cette option. Ne supprimez pas les autres fichiers de votre carte.
4. Remettez la carte dans la console et démarrez Atmosphère.
5. Lancez Tears of the Kingdom en version **1.4.3**.

Le sysmodule doit être installé et configuré pour votre pack avant le lancement. Si le pack que vous avez reçu ne contient pas les fichiers nécessaires ou si vous ne savez pas quel fichier utiliser, ne devinez pas : demandez une version déjà préparée.

## 2. Relier la Switch au PC

1. Connectez la Switch et le PC au même réseau Wi-Fi ou Ethernet.
2. Sur la Switch, ouvrez **Paramètres de la console → Internet** et relevez son adresse IP.
3. Vérifiez que le PC peut joindre la console sur le réseau.
4. Ouvrez le fichier de configuration du pont PC. Dans la partie `switch`, l'adresse `host` doit correspondre à l'adresse IP de votre Switch.
5. Le port et le mode doivent correspondre au sysmodule installé. Pour le sysmodule TOTK Crowd Control, le réglage prévu est le port `6500` et le mode `native`.

Ne partagez jamais publiquement le jeton de connexion présent dans la configuration.

## 3. Démarrer le pont PC

- **Windows :** double-cliquez sur `LANCER-WINDOWS.bat`.
- **Linux :** ouvrez un terminal dans le dossier du projet et lancez `./LANCER-LINUX.sh`.

La fenêtre de pilotage doit s'ouvrir. Elle permet notamment de voir l'état de la connexion, les effets en cours, l'historique et les récompenses.

Si la fenêtre graphique ne s'ouvre pas sous Linux, il est possible que le paquet système `python3-tk` manque. La page de pilotage web peut rester accessible à l'adresse indiquée dans le journal du programme, généralement `http://127.0.0.1:8080`.

## 4. Préparer les récompenses Twitch

1. Autorisez la connexion Twitch lorsque le programme vous le demande.
2. Dans l'interface, vérifiez que la Switch est indiquée comme connectée et que le jeu est reconnu.
3. Dans l'onglet **Récompenses**, testez les effets un par un.
4. Ne cochez **Validé** que pour les effets que vous avez réellement vérifiés en jeu.
5. Dans **Outils**, utilisez la synchronisation des récompenses Twitch pour publier les récompenses validées.

Commencez avec les effets les plus simples. Laissez les commandes instables désactivées.

## Pendant le stream

- L'interrupteur général permet de mettre Crowd Control en pause.
- L'onglet **Tableau de bord** affiche les effets actifs et la file d'attente.
- L'onglet **Historique** permet de consulter les actions et, pendant la période prévue, de rembourser une demande.
- Vous pouvez bloquer un spectateur depuis l'historique ou l'onglet **Spectateurs**.

La fenêtre de remboursement est de 120 secondes par défaut. Une fois la demande validée par Twitch, elle ne peut plus être remboursée depuis le programme.

## En cas de problème

- **La console est injoignable :** vérifiez que le PC et la Switch sont sur le même réseau et que l'adresse IP est correcte.
- **Le jeu n'est pas reconnu :** vérifiez que Tears of the Kingdom est bien en version 1.4.3. N'essayez pas de forcer les effets avec une autre version.
- **Un effet ne fonctionne pas :** arrêtez les tests, désactivez cet effet et consultez le journal.
- **Un message parle d'authentification :** le jeton de la configuration PC doit correspondre à celui utilisé lors de la préparation du sysmodule.

Pour arrêter proprement, fermez le programme PC normalement avant d'éteindre la console.
