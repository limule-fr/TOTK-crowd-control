# TOTK Crowd Control : guide général du streamer

TOTK Crowd Control permet aux spectateurs d'influencer une partie de **The Legend of Zelda: Tears of the Kingdom** grâce aux récompenses de points de chaîne Twitch.

Ce guide présente le fonctionnement général. Pour l'installation, utilisez le guide correspondant à votre plateforme :

- `README-switch.md` pour une Nintendo Switch ;
- `README-yuzu.md` pour Yuzu sur PC.

## Ce qu'il faut avant le stream

- Une chaîne Twitch affiliée ou partenaire, avec les points de chaîne activés.
- Tears of the Kingdom en version **1.4.3**.
- Le pack TOTK Crowd Control préparé pour votre plateforme.
- Une connexion Internet pour Twitch.
- Une connexion réseau locale entre le PC et la Switch, si vous jouez sur console.

Le programme PC doit rester ouvert pendant toute la session. Il sert de lien entre Twitch et le jeu.

## Démarrage rapide

1. Démarrez votre jeu sur la plateforme choisie.
2. Lancez le programme TOTK Crowd Control avec le fichier prévu pour cette plateforme.
3. Connectez votre compte Twitch lorsque le programme vous le demande.
4. Attendez que le programme confirme que le jeu est reconnu.
5. Ouvrez l'onglet **Récompenses** et testez les effets que vous comptez proposer.
6. Activez uniquement les effets que vous avez testés et validés.
7. Synchronisez les récompenses avec Twitch.

Ne lancez pas le stream avec des effets non vérifiés. Les spectateurs ont déjà suffisamment de façons de transformer une soirée tranquille en incident diplomatique.

## Comprendre l'interface

### Tableau de bord

Affiche les effets en cours, la file d'attente, le chat Twitch et les messages du programme.

Le bouton général **Crowd Control activé/désactivé** permet de mettre les effets en pause.

### Historique

Affiche les actions déclenchées par les spectateurs, leur résultat et le coût en points.

Selon le statut de la demande, vous pouvez :
- rembourser une demande encore en attente ;
- bloquer un spectateur ;
- exporter l'historique au format CSV.

### Récompenses

Permet de tester les effets, de les activer ou de les désactiver et de marquer ceux qui ont été vérifiés.

Ne publiez pas une récompense simplement parce que son nom semble amusant. Vérifiez d'abord son effet réel dans le jeu.

### Spectateurs

Affiche les spectateurs bloqués. Un spectateur bloqué ne peut plus déclencher d'effet ; ses nouvelles demandes sont remboursées automatiquement lorsque Twitch le permet.

### Réglages et outils

Permettent d'ajuster les paramètres de connexion et d'utiliser les outils de diagnostic ou de calibration disponibles.

Ne modifiez pas les paramètres avancés si vous ne savez pas à quoi ils servent.

## Remboursements

Par défaut, une demande reste remboursable pendant **120 secondes**.

Pendant ce délai, le bouton **Rembourser** permet d'annuler la demande et de rendre les points au spectateur. Une fois la demande validée par Twitch, le remboursement manuel n'est plus possible.

Le programme rembourse aussi automatiquement certaines demandes refusées, par exemple si un effet est désactivé, si le jeu n'est pas prêt ou si la file d'attente est pleine.

## Conseils pour un stream sans catastrophe

- Commencez avec peu de récompenses.
- Testez chaque effet avant de le rendre disponible.
- Gardez les commandes instables désactivées.
- Surveillez le tableau de bord et l'historique.
- Utilisez l'interrupteur général dès qu'un comportement paraît anormal.
- Ne partagez jamais les fichiers de configuration contenant des jetons ou des identifiants privés.
- Fermez le programme proprement à la fin du stream.

## Limites et avertissements

TOTK Crowd Control est un projet expérimental. La version 0.4.0 vise Tears of the Kingdom 1.4.3, mais les essais sur une vraie Switch et sur une vraie installation de Yuzu ne sont pas confirmés dans la documentation de cette version.

Une mise à jour du jeu, de la console ou de l'émulateur peut rendre les effets incompatibles. N'essayez pas de contourner un refus de version ou un avertissement de sécurité.

En cas de doute, désactivez Crowd Control, arrêtez les tests et conservez le journal du programme pour le diagnostic.
