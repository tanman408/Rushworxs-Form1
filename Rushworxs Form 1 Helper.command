#!/bin/sh
# Double-click (Mac) to open the Rushworxs Form 1 Helper in your browser (the window version). Leave this window open.
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "First time on this computer: setting up the helper. This takes a few minutes."
  sh ./install.sh
fi
if [ ! -x .venv/bin/python ]; then
  echo "Setup didn't finish: see the messages above."
  exit 1
fi
exec .venv/bin/python src/gui.py
