#!/usr/bin/env bash
# The files are generated, so no video or sound has to be stored here.
set -eu
python3 "$(dirname "$0")/../../scripts/self_test.py" --make-files . --with-recordings
