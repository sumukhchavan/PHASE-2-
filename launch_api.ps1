# launch_api.ps1
# Starts the Flask API server + WebSocket on port 5001
# Run from: s:\hybrid-svm-rf-ddos\hybrid-svm-rf-ddos\
# REST : http://localhost:5001/api/*
# WS   : ws://localhost:5001
# Mobile: http://localhost:5001/mobile

$env:PYTHONIOENCODING = "utf-8"
Set-Location "s:\hybrid-svm-rf-ddos\hybrid-svm-rf-ddos"
python api/app.py
