#!/bin/sh
cd "$(dirname "$0")/online" && exec python3 web_server.py ${1:-8080}
