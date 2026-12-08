# Coeur commun des événements de téléportation

Ce dossier contient la première brique C++ portable destinée aux intégrations Switch,
Yuzu, Ryujinx, Eden et Ryubing.

## Contenu

- `teleport_event.hpp` : politique commune, sans dépendance à libnx, à un émulateur,
  au réseau ou au rendu graphique.
- `test_teleport_event.cpp` : tests autonomes du comportement commun.

## Règles implémentées

- Probabilité normale : 1/1000, soit 0,1 %, par téléportation réussie.
- `!nexttp` est accepté uniquement depuis l'identifiant Twitch numérique configuré.
- La commande arme le prochain TP, elle ne déclenche jamais l'écran directement.
- L'activation forcée est consommée par un seul TP.
- Le seul point d'entrée qui peut démarrer l'événement est `on_teleport_succeeded`.
- L'affichage actif ne dépasse jamais 5000 ms.
- Une seconde activation pendant un affichage déjà actif ne prolonge pas sa durée.

## Contrat de l'adaptateur de plateforme

Chaque intégration doit :

1. Authentifier la commande Twitch en utilisant le `user_id` numérique, pas le pseudo.
2. Appeler `on_chat_command(user_id, "!nexttp")` après validation de la commande.
3. Détecter un TP réellement réussi dans le jeu.
4. Tirer un entier uniforme dans `[0, 999]`.
5. Appeler `on_teleport_succeeded(monotonic_ms, roll)` uniquement à la fin de ce TP.
6. Si le résultat est `RandomTriggered` ou `ForcedTriggered`, afficher l'overlay.
7. Appeler `tick(monotonic_ms)` dans sa boucle normale et masquer l'overlay si `tick` renvoie `true`.

Ne jamais appeler `on_teleport_succeeded` sur un simple changement de scène, un chargement
ordinaire, un menu, un combat ou une image capturée. La confirmation du TP appartient à
l'adaptateur propre au jeu et à la plateforme.

Le coeur ne contient volontairement aucun hook ExeFS, aucune adresse mémoire et aucun code
de rendu. Ces éléments devront être implémentés et validés séparément pour chaque version
du binaire TOTK.

## Compilation des tests

Depuis la racine du dépôt :

```sh
g++ -std=c++17 -Wall -Wextra -Wpedantic -O2 \
  shared/core/test_teleport_event.cpp \
  -o /tmp/test_teleport_event

/tmp/test_teleport_event
```

## Configuration

L'identifiant Twitch propriétaire doit être l'ID numérique stable du compte.
Ne pas mettre `limule_toukour` dans ce champ : le nom d'utilisateur peut changer.
Aucun identifiant réel n'est codé en dur dans le coeur.
