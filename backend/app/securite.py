"""Bac à sable, liste blanche et journal des appels d'outils."""
from __future__ import annotations

import functools
import json
import logging
import os
import time
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path

# Dossier de base : les racines des blocs ("workspace/data"...) sont relatives à lui.
BASE_DIR = Path(os.getenv("AGENTFLOW_BASE", Path(__file__).resolve().parent.parent))
JOURNAL = Path(os.getenv("AGENTFLOW_JOURNAL", BASE_DIR / "journal_outils.jsonl"))

# Contexte de l'exécution en cours (rempli par le moteur), utilisé par le journal.
contexte_execution: ContextVar[dict] = ContextVar("contexte_execution", default={})

log = logging.getLogger("agentflow.outils")


class ErreurOutil(Exception):
    """Erreur prévue, renvoyée au modèle sous forme de message lisible."""


def racine_absolue(racine: str | Path) -> Path:
    """Résout le dossier racine d'un bloc (relatif au dossier de base)."""
    p = Path(racine)
    if not p.is_absolute():
        p = BASE_DIR / p
    return p.resolve()


def chemin_sur(racine: Path, relatif: str) -> Path:
    """Résout un chemin donné par le modèle et vérifie qu'il reste sous la racine."""
    if relatif is None or str(relatif).strip() == "":
        relatif = "."
    if Path(relatif).is_absolute() or str(relatif).startswith(("/", "\\")):
        raise ErreurOutil(f"Chemin absolu refusé : {relatif}")
    racine = racine.resolve()
    cible = (racine / relatif).resolve()
    if not cible.is_relative_to(racine):
        raise ErreurOutil(f"Chemin hors du dossier autorisé : {relatif}")
    return cible


def verifier_extension(chemin: Path, autorisees: list[str]) -> None:
    ext = chemin.suffix.lower()
    if ext not in {e.lower() for e in autorisees}:
        raise ErreurOutil(
            f"Extension non autorisée : {ext or '(aucune)'}. Autorisées : {', '.join(autorisees)}"
        )


def journaliser(fonction):
    """Décorateur : journalise l'appel et transforme toute erreur en message lisible."""

    @functools.wraps(fonction)
    def enveloppe(*args, **kwargs):
        debut = time.perf_counter()
        try:
            resultat = fonction(*args, **kwargs)
        except ErreurOutil as e:
            resultat = f"Erreur : {e}"
        except Exception as e:  # jamais d'exception qui arrête l'agent
            resultat = f"Erreur : {type(e).__name__} : {e}"
        duree_ms = round((time.perf_counter() - debut) * 1000, 1)
        ctx = contexte_execution.get()
        entree = {
            "date": datetime.now(timezone.utc).isoformat(),
            "workflow": ctx.get("workflow_id"),
            "execution": ctx.get("run_id"),
            "fonction": fonction.__name__,
            "arguments": kwargs or list(args),
            "duree_ms": duree_ms,
            "resultat": str(resultat)[:500],
        }
        try:
            with JOURNAL.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entree, ensure_ascii=False, default=str) + "\n")
        except OSError:
            pass
        log.info("%s %s -> %s ms", fonction.__name__, kwargs, duree_ms)
        return resultat

    return enveloppe
