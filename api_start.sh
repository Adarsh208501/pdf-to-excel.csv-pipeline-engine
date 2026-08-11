#!/bin/bash
echo "starting api ..."
source .venv/bin/activate
# nohup python app.py &
pm2 start "gunicorn -w 2 --reload --timeout 600 -b :8001 api:app" --name pdf-to-exl