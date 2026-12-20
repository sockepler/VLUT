#!/bin/bash
# Start the VLUT desktop GUI from the install directory.
cd "$(dirname "$0")"
exec ./venv/bin/vlut "$@"
