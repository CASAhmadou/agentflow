"""Tool02 — Système de fichiers. Fabrique liée à un dossier racine."""
from __future__ import annotations

import json
import shutil
from datetime import datetime

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, Field

from app.schemas import FsData
from app.securite import (
    ErreurOutil,
    chemin_sur,
    journaliser,
    racine_absolue,
    verifier_extension,
)

MAX_LECTURE = 20 * 1024  # 20 Ko
MAX_ENTREES = 200
FONCTIONS_ECRITURE = {"fs_ecrire_texte", "fs_creer_dossier", "fs_deplacer", "fs_supprimer"}


class ArgsLister(BaseModel):
    dossier: str = Field(default=".", description="Dossier relatif au dossier de travail ('.' = racine)")
    motif: str = Field(default="*", description="Motif de filtre, ex. *.xlsx")


class ArgsFichier(BaseModel):
    fichier: str = Field(description="Chemin du fichier relatif au dossier de travail")


class ArgsEcrire(ArgsFichier):
    contenu: str = Field(description="Texte à écrire")


class ArgsDossier(BaseModel):
    dossier: str = Field(description="Chemin du dossier relatif au dossier de travail, ex. archives")


class ArgsDeplacer(BaseModel):
    source: str = Field(description="Fichier à déplacer, ex. data/notes_M2GL.xlsx")
    destination: str = Field(description="Dossier ou chemin de destination, ex. archives")


def fabrique_fs(config: FsData) -> list[BaseTool]:
    racine = racine_absolue(config.root)
    extensions = config.extensions

    def relatif(p) -> str:
        return p.relative_to(racine).as_posix() or "."

    @tool(args_schema=ArgsLister)
    @journaliser
    def fs_lister(dossier: str = ".", motif: str = "*") -> str:
        """Liste les fichiers et dossiers d'un dossier (noms, tailles, dates de modification)."""
        d = chemin_sur(racine, dossier)
        if not d.is_dir():
            raise ErreurOutil(f"Dossier introuvable : {dossier}")
        entrees = []
        for p in sorted(d.glob(motif or "*")):
            if not p.resolve().is_relative_to(racine):
                continue
            s = p.stat()
            entrees.append({
                "nom": relatif(p),
                "type": "dossier" if p.is_dir() else "fichier",
                "taille_octets": None if p.is_dir() else s.st_size,
                "modifie_le": datetime.fromtimestamp(s.st_mtime).isoformat(timespec="seconds"),
            })
        reponse = {"entrees": entrees[:MAX_ENTREES]}
        if len(entrees) > MAX_ENTREES:
            reponse["avertissement"] = f"Liste tronquée à {MAX_ENTREES} entrées."
        return json.dumps(reponse, ensure_ascii=False)

    @tool(args_schema=ArgsFichier)
    @journaliser
    def fs_lire_texte(fichier: str) -> str:
        """Lit un fichier texte (limité à 20 Ko)."""
        p = chemin_sur(racine, fichier)
        verifier_extension(p, extensions)
        if not p.is_file():
            raise ErreurOutil(f"Fichier introuvable : {fichier}")
        donnees = p.read_bytes()[:MAX_LECTURE]
        try:
            texte = donnees.decode("utf-8")
        except UnicodeDecodeError:
            raise ErreurOutil(f"{fichier} n'est pas un fichier texte (pour un .xlsx, utilise les outils Excel).")
        if p.stat().st_size > MAX_LECTURE:
            texte += "\n[... tronqué à 20 Ko]"
        return texte

    @tool(args_schema=ArgsEcrire)
    @journaliser
    def fs_ecrire_texte(fichier: str, contenu: str) -> str:
        """Crée ou remplace un fichier texte. Action d'écriture."""
        p = chemin_sur(racine, fichier)
        verifier_extension(p, extensions)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(contenu, encoding="utf-8")
        return f"Fichier écrit : {relatif(p)}"

    @tool(args_schema=ArgsDossier)
    @journaliser
    def fs_creer_dossier(dossier: str) -> str:
        """Crée un dossier (et ses parents). Action d'écriture."""
        d = chemin_sur(racine, dossier)
        if d.exists() and not d.is_dir():
            raise ErreurOutil(f"Un fichier porte déjà ce nom : {dossier}")
        d.mkdir(parents=True, exist_ok=True)
        return f"Dossier prêt : {relatif(d)}"

    @tool(args_schema=ArgsDeplacer)
    @journaliser
    def fs_deplacer(source: str, destination: str) -> str:
        """Déplace un fichier vers un dossier ou un nouveau chemin. Action d'écriture."""
        src = chemin_sur(racine, source)
        if not src.is_file():
            raise ErreurOutil(f"Fichier source introuvable : {source}")
        verifier_extension(src, extensions)
        dst = chemin_sur(racine, destination)
        if dst.is_dir():
            dst = dst / src.name
        verifier_extension(dst, extensions)
        if dst.exists():
            raise ErreurOutil(f"La destination existe déjà : {relatif(dst)}")
        if not dst.parent.is_dir():
            raise ErreurOutil(f"Dossier de destination introuvable : {relatif(dst.parent)} (crée-le d'abord)")
        shutil.move(str(src), str(dst))
        return f"Déplacé : {relatif(src)} -> {relatif(dst)}"

    @tool(args_schema=ArgsFichier)
    @journaliser
    def fs_supprimer(fichier: str) -> str:
        """Supprime un fichier. Action d'écriture, désactivée par défaut."""
        p = chemin_sur(racine, fichier)
        verifier_extension(p, extensions)
        if not p.is_file():
            raise ErreurOutil(f"Fichier introuvable : {fichier}")
        p.unlink()
        return f"Supprimé : {relatif(p)}"

    outils = [fs_lister, fs_lire_texte]
    if config.allow_write:
        outils += [fs_ecrire_texte, fs_creer_dossier, fs_deplacer]
    if config.allow_delete:
        outils.append(fs_supprimer)
    for t in outils:
        t.metadata = {"ecrit": t.name in FONCTIONS_ECRITURE, "validation": config.human_review}
    return outils
