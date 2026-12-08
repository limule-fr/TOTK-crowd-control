# Contrat des adaptateurs de plateforme

Le coeur partagé définit les règles de l'événement. Il ne prétend pas rendre les hooks ou le
rendu graphique identiques sur les cinq environnements.

| Environnement | Adaptateur à développer | État |
|---|---|---|
| Nintendo Switch / Atmosphère | Hook de TP et rendu dans le jeu, adapté au binaire Switch | À développer |
| Yuzu | Hook et rendu adaptés au build d'émulateur ciblé | À développer |
| Ryujinx | Hook et rendu adaptés au build d'émulateur ciblé | À développer |
| Eden | Vérifier le format de patch et le moteur de rendu, puis adapter | À développer |
| Ryubing | Vérifier le format de patch et le moteur de rendu, puis adapter | À développer |

## Frontière commune

L'adaptateur fournit seulement trois éléments au coeur :

- une commande propriétaire déjà identifiée par son ID Twitch numérique ;
- un signal `teleport_succeeded` émis après confirmation du TP ;
- un nombre aléatoire uniforme entre 0 et 999.

Le coeur retourne une décision. L'adaptateur gère ensuite le rendu local, sans déplacer la
règle de probabilité dans cinq implémentations différentes.

## Tests

Le coeur commun est testable sur PC sans posséder la Switch ni un émulateur.
En revanche, la détection réelle du TP, l'injection ExeFS et le rendu plein écran exigent des
tests sur chaque environnement cible. La compatibilité ne doit être annoncée qu'après ces
tests.
