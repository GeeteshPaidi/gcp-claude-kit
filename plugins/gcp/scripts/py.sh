#!/usr/bin/env bash
# run a hook script with the first working python 3.8+ (python3 on linux, python or py on windows)
# no python at all: exit 0 so a missing interpreter never blocks work
for p in python3 python py; do
  if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 8))' >/dev/null 2>&1; then
    exec "$p" "$@"
  fi
done
exit 0
