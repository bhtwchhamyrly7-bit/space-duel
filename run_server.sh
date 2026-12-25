#!/bin/sh
cd "$(dirname "$0")/online" && exec python3 server.py ${1:-5555}
