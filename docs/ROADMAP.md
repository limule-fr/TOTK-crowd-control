# Feuille de route

## v0.1.0 — Pont PC (fait)
## v0.2.1 — Sysmodule et effets (version précédente)

## v0.2.2 — Correctifs backend Switch
- Client IPC `dmnt:cht` local, sans supposer que libnx exporte les symboles Atmosphère.
- Métadonnées conformes à `DmntCheatProcessMetadata` (`address_space_extents`).
- Initialisation explicite des champs `Extent`, inclusion réseau corrigée, nettoyage des sessions HID/DMNT.
- Les stubs PC ne déclarent plus une API DMNT fictive.
- Compilation réelle devkitPro et packaging `exefs.nsp` restent à valider sur la machine cible.
- [x] Sysmodule C++ complet, testé sur PC (noyau) et en croisé avec le client Python
- [x] Patchs avec expiration côté console, filtres de gravité embarqués, jeton, journal de restauration
- [x] 83 effets dont 42 patchs issus de la liste de cheats 1.4.3
- [ ] **Compiler le sysmodule avec devkitPro** et corriger les éventuelles différences d'API libnx
- [ ] **Premiers essais sur console** : boutons, puis patchs, puis gravité (panneau de calibration)
- [ ] Confirmer le pointeur `link_vy` et le sens de « Dégâts x2/x4 »

## Plus tard
- [ ] PV, rubis, objets, téléportation : nécessitent des adresses à établir pour la 1.4.3
- [ ] Émulateur : adaptateur dédié (méthode d'accès mémoire et manette virtuelle à choisir)
