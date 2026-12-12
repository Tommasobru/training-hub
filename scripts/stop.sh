#!/bin/bash
# Arresta Training Hub (server web + bot Telegram).
PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR" && .venv/bin/python run_app.py --stop
