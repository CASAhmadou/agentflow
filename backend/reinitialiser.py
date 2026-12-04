"""Remet le dossier de travail dans son état initial (pour rejouer la démo).

    uv run python reinitialiser.py
"""
import shutil
from pathlib import Path

ICI = Path(__file__).resolve().parent
WORKSPACE = ICI / "workspace"

if WORKSPACE.exists():
    shutil.rmtree(WORKSPACE)
(WORKSPACE / "data").mkdir(parents=True)
shutil.copy(ICI / "donnees_initiales" / "notes_M2GL.xlsx", WORKSPACE / "data" / "notes_M2GL.xlsx")
print("Dossier de travail réinitialisé : workspace/data/notes_M2GL.xlsx")
