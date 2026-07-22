# launch_dashboard.ps1
# Starts the Dashboard server on port 5000
# Run from: s:\hybrid-svm-rf-ddos\hybrid-svm-rf-ddos\
# Open: http://localhost:5000

$env:PYTHONIOENCODING = "utf-8"
Set-Location "s:\hybrid-svm-rf-ddos\hybrid-svm-rf-ddos"
python dashboard/app.py
