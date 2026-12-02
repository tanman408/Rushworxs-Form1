#!/bin/sh
# Double-click (Mac) to open the Rushworxs Form 1 Helper in your browser (the window version). Leave this window open.
cd "$(dirname "$0")" || exit 1
ready() { [ -x .venv/bin/python ] && .venv/bin/python -c "import yaml, fitz, playwright" >/dev/null 2>&1; }
if ! ready; then
  echo "First time on this computer: setting up the helper. This takes a few minutes."
  echo
  sh ./install.sh
fi
if ! ready; then
  echo
  echo "Setup didn't finish: see the messages above."
  exit 1
fi
exec .venv/bin/python src/gui.py
