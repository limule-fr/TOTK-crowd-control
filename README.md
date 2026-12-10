# TOTK Crowd Control Crash Logger 0.2.3

Pack d'intégration autonome pour ajouter des journaux persistants et des breadcrumbs au sysmodule TOTK Crowd Control.

Voir [`docs/INTEGRATION.md`](docs/INTEGRATION.md) pour les étapes d'intégration.

**Important :** ce pack détecte les arrêts non propres au lancement suivant. Il ne prétend pas intercepter toutes les exceptions fatales ni connaître automatiquement leur cause. Les rapports d'Atmosphère restent nécessaires pour le diagnostic bas niveau.

## Pont PC et interface du streamer (0.3.0)

Le pont PC (Python) dispose d'une fenêtre de pilotage : historique, remboursements, blocage de spectateurs, interrupteur général, réglages. Voir [`docs/INTERFACE.md`](docs/INTERFACE.md).

## Émulateur Yuzu (0.4.0)

Version émulateur par le stub GDB de Yuzu, avec manette virtuelle : voir [`docs/YUZU.md`](docs/YUZU.md).
