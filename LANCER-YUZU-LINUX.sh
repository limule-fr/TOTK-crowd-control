#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
PYTHONPATH=bridge python3 -m totk_cc --config bridge/config.json --target yuzu "$@"
