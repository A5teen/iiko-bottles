#!/usr/bin/env bash
# Интерактивный установщик iikoOffice в Bottles.
# Запуск: ./install.sh   (или с аргументами — передаются iiko-bottles.py)
set -e
cd "$(dirname "$0")"
exec python3 iiko-bottles.py "${@:-menu}"
