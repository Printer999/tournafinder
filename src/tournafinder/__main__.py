"""Ermöglicht den Start per ``python -m tournafinder``.

Wird u.a. vom Befehl ``tournafinder service start`` als Fallback
verwendet, wenn das Konsolen-Skript nicht direkt auffindbar ist.
"""

from . import main

if __name__ == "__main__":
    main()