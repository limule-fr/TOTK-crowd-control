# Intégration du logger TOTK Crowd Control 0.2.3

## Ce que fait le module

- écrit `current.log` sur la carte SD ;
- conserve le journal précédent dans `previous.log` ;
- écrit un rapport de récupération dans `crash.log` si le marqueur de la session précédente existe encore ;
- conserve la dernière étape via `last-stage.txt` ;
- enregistre les codes `Result` en hexadécimal.

Le rapport de récupération signale un arrêt non propre. Il ne peut pas, à lui seul, déterminer la cause exacte d'une exception fatale.

## 1. Copier les fichiers

Extraire le ZIP à la racine du projet. Les fichiers seront placés dans :

```text
switch/sysmodule/logger/logger.hpp
switch/sysmodule/logger/logger.cpp
```

## 2. Ajouter la source au build

Dans `switch/sysmodule/Makefile`, ajouter `logger/logger.cpp` à la variable des sources C++ existante.

Exemple si le Makefile utilise `SOURCES` :

```make
SOURCES += logger/logger.cpp
```

Si le Makefile construit déjà automatiquement tous les `.cpp` du dossier, ne pas ajouter cette ligne une deuxième fois.

Vérifier que le dossier `switch/sysmodule/logger` est inclus dans les chemins d'en-têtes si le build ne résout pas les includes relatifs.

## 3. Initialiser le logger

Le logger suppose que le sysmodule a déjà initialisé le service FS et monté `sdmc:`. Il ne monte ni ne démonte SDMC lui-même, pour éviter de perturber un montage géré ailleurs.

Dans `main.cpp` :

```cpp
#include "logger/logger.hpp"
```

Après l'initialisation FS/SDMC existante :

```cpp
if (!cc::log::initialize()) {
    // Ne pas faire échouer le sysmodule uniquement parce que le logger
    // ne peut pas écrire sur la SD.
}
cc::log::breadcrumb("startup: logger initialized");
```

Si le projet ne monte pas encore SDMC, il faut d'abord ajouter son initialisation FS conformément à l'architecture existante. Ne pas appeler `fsdevMountSdmc()` à l'aveugle si un autre composant le fait déjà.

## 4. Ajouter les points de diagnostic

Exemples à placer aux étapes réelles du programme :

```cpp
cc::log::breadcrumb("startup: before dmnt connection");
Result rc = /* appel IPC existant */;
if (R_FAILED(rc)) {
    CC_LOG_RESULT(cc::log::Level::Error, "DMNT", "Connect to dmnt:cht", rc);
    // traitement d'erreur existant
} else {
    CC_LOG_INFO("DMNT", "Connected to dmnt:cht");
}

cc::log::breadcrumb("runtime: before Twitch bridge initialization");
```

Utiliser les macros :

```cpp
CC_LOG_DEBUG("CORE", "debug message");
CC_LOG_INFO("CORE", "initialization complete");
CC_LOG_WARN("NETWORK", "connection delayed");
CC_LOG_ERROR("IPC", "request failed");
CC_LOG_CRITICAL("CORE", "fatal internal state");
```

Ne pas placer de breadcrumb dans une boucle exécutée très fréquemment : chaque mise à jour écrit sur la SD.

## 5. Arrêt propre

Avant le chemin normal de sortie du sysmodule :

```cpp
cc::log::shutdown();
```

Ne pas appeler `shutdown()` depuis un gestionnaire d'exception fatal non vérifié. Les écritures dans un contexte fatal peuvent être impossibles ou dangereuses.

## 6. Emplacement des journaux

```text
sdmc:/totk-crowd-control/logs/
    current.log
    previous.log
    crash.log
    last-stage.txt
    session.active
```

Après un arrêt non propre, au démarrage suivant, le logger ajoute un diagnostic à `crash.log` puis démarre un nouveau `current.log`.

## 7. Limites importantes

- Le logger ne peut pas garantir l'écriture pendant une exception fatale, une perte d'alimentation ou un blocage dur.
- Il ne récupère pas automatiquement les registres CPU ni la pile d'appels.
- Pour les exceptions fatales, récupérer aussi les rapports d'Atmosphère depuis la SD et les analyser séparément.
- Les opérations de journalisation sont synchrones et font des écritures SD. Garder les messages concis et peu fréquents.
- Le logger n'est pas thread-safe dans cette première version. Si plusieurs threads écrivent simultanément, ajouter une synchronisation adaptée ou centraliser les écritures sur un seul thread.
- Vérifier les permissions FS/SDMC du sysmodule dans le NPDM et tester d'abord avec un build de développement.
