"""Punto de entrada del programa empaquetado (PyInstaller)."""
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from ark_ai.cli import main

    sys.exit(main())
