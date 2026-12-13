#!/bin/bash
# Beendet den lokalen Auditmanager-Server.
PID=$(lsof -ti tcp:8765 -sTCP:LISTEN)
[ -n "$PID" ] && kill $PID && echo "Auditmanager beendet." || echo "Auditmanager lief nicht."
