#!/bin/bash
# Start the India Stock Market Trading AI web application
cd "$(dirname "$0")"

echo "Starting backend on port 5000 ..."
cd backend
exec python3 app.py
