#!/usr/bin/env bash
# Pobiera zbiór "Adult" (Census Income) z UCI Machine Learning Repository (DOI: 10.24432/C5XW20)
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p data
curl -L -o data/adult.zip https://archive.ics.uci.edu/static/public/2/adult.zip
unzip -o data/adult.zip -d data
echo "OK: data/adult.data, data/adult.test, data/adult.names"
