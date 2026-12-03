# Architecture technique (v0.2)

## Pourquoi un sysmodule maison, et pas seulement sys-botbase
Le pont PC pilotait la console commande par commande, avec trois faiblesses : un effet restait appliqué si le PC
tombait en panne, la gravité (15 écritures/s) dépendait de la qualité du Wi-Fi, et les erreurs d'écriture
n'étaient pas signalées. Le sysmodule règle ces trois points. Il utilise les mêmes services système que sys-botbase
(`dmnt:cht` pour la mémoire du jeu, `hid:dbg` pour la manette virtuelle) : il n'est pas lié au processus du jeu.

## Couches du sysmodule
`protocol.hpp` (pur C++, testé sur PC) → `Backend` (interface) → `backend_switch.hpp` (libnx) → `main.cpp` (réseau).
Boucle unique de 4 ms, sans thread : sockets non bloquants, séquences de boutons en machine à états, filtres cadencés.

## Garde-fous (côté console)
* Journal de patchs (64 max) : octets d'origine mémorisés ; `ttl_ms` à l'écriture ; restauration en ordre inverse.
* Perte du PC : silence TCP de 20 s = liaison coupée ; 30 s plus tard, patchs restaurés ; manette remise à zéro.
* Jeu relancé (pid différent) : journal et filtres vidés sans rien écrire (mémoire neuve).
* Panne passagère de `dmnt:cht` : l'état connu est conservé, rien n'est effacé.
* Écritures limitées à l'espace du processus ; code modifiable seulement par `pokeMain` ; chaînes de pointeurs validées
  à chaque saut ; valeurs de gravité non finies ou |v| > 200 ignorées ; 5 erreurs de suite = filtre arrêté.

## Flux d'une récompense
1. EventSub (rejeu filtré par `message_id`) → `reward_id` → `effect_id` (`data/state.json`).
2. `Engine.submit` : jeu et version corrects, activé et validé, recharge, file ; refus = remboursement.
3. Exécution : relecture des octets d'origine → écriture avec `ttl` → restauration à l'échéance. Succès = FULFILLED.
   Gravité : `filterStart` envoyé une fois, la console fait le reste.

## Types d'effets
`patch` (instructions ARM64, parties « cave de code » écrites avant le branchement et retirées après), `buttons`,
`stick`, `memory_filter`, `memory_write`, `planned`.

## Limites connues
* Jamais exécuté sur une vraie console. La gravité repose sur une hypothèse (vitesse verticale).
* Les caves de code sont supposées nulles à l'origine ; sinon le pont refuse d'écrire (sans risque).
* « Dégâts x2/x4 » : le sens (infligés ou reçus) est à confirmer en jeu.
