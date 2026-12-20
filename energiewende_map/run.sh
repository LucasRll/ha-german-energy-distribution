#!/usr/bin/with-contenv bashio
bashio::log.info "Starting Energiewende Map …"
cd /app
exec python3 -u server.py --port 8099 --data /data
