#!/bin/bash
# Load newscraft .env and run command using venv
set -a
source ~/newscraft/.env
set +a
~/newscraft/.venv/bin/python "$@"