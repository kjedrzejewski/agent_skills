#!/usr/bin/env bash
# The clips are generated, so no video has to be stored here.
set -eu
python3 "$(dirname "$0")/../../scripts/self_test.py" --make-files .
