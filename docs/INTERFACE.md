# Interface du streamer (0.3.0)

## Lancement
`LANCER-WINDOWS.bat` (ou `./LANCER-LINUX.sh`) ouvre le terminal et pose deux questions, l'une après l'autre :

```
/> local switch's IP : 192.168.1.12
/> disable unstable commands (recommended) [Y/N] : Y
```
Entrée = garder la valeur proposée (celle de `config.json`). L'IP accepte `192.168.1.12:6500`. Les réponses sont enregistrées.
La fenêtre s'ouvre ensuite ; le terminal reste visible (journal brut). `--yes` supprime les questions, `--no-gui` supprime la fenêtre.

Sous Linux, la fenêtre demande le paquet système `python3-tk` ; sans lui (ou sans écran), le programme continue avec la page
web seule (http://127.0.0.1:8080) et vous le dit.

## Onglets
| Onglet | Contenu |
|---|---|
| Tableau de bord | interrupteur **Crowd Control activé/désactivé**, état Twitch/console, effets en cours (compte à rebours), file, chat, journal |
| Historique | qui a fait quoi, quand, pour combien de points, avec quel résultat ; boutons **Rembourser**, **Bloquer ce spectateur**, export CSV |
| Récompenses | activer/désactiver chaque récompense, la valider, la tester ; stabilité de chaque effet |
| Spectateurs | liste des spectateurs bloqués, activité par spectateur |
| Réglages | adresse/port/jeton/mode de la console, délais, tailles de file, fenêtre de remboursement, commandes instables |
| Outils | calibration de la gravité, réparation du jeu, synchronisation des récompenses Twitch |

## Interrupteur général
Désactivé : rien n'est appliqué au jeu, les effets en cours sont arrêtés et le jeu remis en ordre, la file d'attente est
remboursée, les récompenses Twitch sont masquées. Le réglage est conservé au prochain lancement.

## Remboursement
Twitch n'autorise la modification d'une demande que tant qu'elle est « en attente » (non validée). Le pont garde donc chaque
demande en attente pendant la **fenêtre de remboursement** (120 s par défaut, réglable ; 0 = valider tout de suite, donc plus de
remboursement manuel). Pendant ce délai, **Rembourser** :
1. annule la demande chez Twitch (points rendus) ; si Twitch refuse, rien d'autre n'est modifié ;
2. arrête l'effet s'il est encore actif ou en file, et remet le jeu en ordre.

Ensuite la demande est **validée** et Twitch ne permet plus de la rembourser (le bouton est grisé). À la fermeture normale du
programme, les demandes encore en attente sont validées. Refus (effet désactivé, instable, console absente, file pleine, spectateur
bloqué, Crowd Control désactivé, échec sur la console) : remboursement **automatique et immédiat**, motif noté dans l'historique.

## Spectateurs bloqués
Un spectateur bloqué ne déclenche plus rien : chaque récompense qu'il achète est remboursée immédiatement, sans aucun effet dans
le jeu. Le blocage retient aussi son identifiant Twitch (un changement de pseudo ne le contourne pas). La case « Annuler et
rembourser aussi ses actions en cours » arrête ce qu'il a déjà lancé.

## Commandes instables
Un effet est marqué `"unstable": true` dans `shared/effects.json` (avec `unstable_reason`) quand son fonctionnement n'est pas
confirmé en jeu : gravité (pointeur supposé), valeurs dérivées, caves de code, sens à confirmer, risque moyen ou élevé.
Avec « disable unstable commands » à Y (recommandé), ils ne deviennent pas des récompenses, et un essai manuel est refusé.
Vous pouvez modifier ce champ à la main pour reclasser un effet.

## Limites connues
* **L'apparence de la fenêtre n'a pas pu être vérifiée** là où elle a été écrite (pas de tkinter, pas d'écran) : la logique et le
  branchement avec le pont sont testés avec un faux tkinter, pas la mise en page, les couleurs ni les polices.
* Les remboursements n'existent que pour les échanges venus de Twitch (pas pour les essais depuis l'interface).
* La page web et l'overlay OBS restent disponibles ; la fenêtre est le poste de pilotage principal.
