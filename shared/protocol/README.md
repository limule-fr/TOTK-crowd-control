# Protocoles

* **Pont ↔ console** : protocole texte de sys-botbase (TCP 6000, lignes terminées par `\r\n`). Commandes utilisées :
  `getTitleID`, `getBuildID`, `peekMain`, `pokeMain`, `pointerAll`, `peekAbsolute`, `pokeAbsolute`, `clickSeq`,
  `clickCancel`, `setStick`, `configure`. Implémentation : `bridge/totk_cc/switch.py`.
* **Pont ↔ tableau de bord** : JSON sur WebSocket, voir `docs/ARCHITECTURE.md`.
* L'ancien « protocole v1 » JSON (v0.0.1) est réservé à un futur mode autonome (v0.3).
