"""Ermöglicht den Start per ``python -m tournament_finder``.

Wird u.a. vom Befehl ``tournament-finder service start`` als Fallback
verwendet, wenn das Konsolen-Skript nicht direkt auffindbar ist.
"""

from . import main

if __name__ == "__main__":
    main()