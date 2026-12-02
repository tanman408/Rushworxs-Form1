#!/bin/sh
# Double-click (Mac) to open the Rushworxs Form 1 Helper in your browser (the window version). Leave this window open.
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "Not installed yet: run ./install.sh first."
  exit 1
fi
exec .venv/bin/python src/gui.py
