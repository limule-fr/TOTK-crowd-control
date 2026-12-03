#!/usr/bin/env bash

cd "$(dirname "$0")"

echo "=== TOTK CROWD CONTROL : SIMULATION ==="
echo

PYTHONPATH=. python3 -m totk_cc --simulate --demo

STATUS=$?

echo
echo "Simulation terminée avec le code : $STATUS"
read -rp "Appuie sur Entrée pour fermer..."
exit "$STATUS"