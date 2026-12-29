#!/usr/bin/env bash
# The clips are generated, so no video has to be stored here. Only the files the task names are placed.
set -eu
all=$(mktemp -d)
python3 "$(dirname "$0")/../../scripts/self_test.py" --make-files "$all"
for name in clip1.mp4; do cp "$all/$name" .; done
rm -r "$all"
