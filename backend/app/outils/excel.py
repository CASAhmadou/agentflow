"""Tool01 — Excel (openpyxl). Fabrique liée à un dossier racine."""
from __future__ import annotations

import json
import re

from langchain_core.tools import BaseTool, tool
from openpyxl import Workbook, load_workbook
from pydantic import BaseModel, ConfigDict, Field

from app.schemas import ExcelData
from app.securite import (
    ErreurOutil,
    chemin_sur,
    journaliser,
    racine_absolue,
    verifier_extension,
)

EXTENSIONS_EXCEL = [".xlsx", ".xlsm"]
MAX_LIGNES = 500
NOTE_FORMULES = (
    "Note : openpyxl ne calcule pas les formules ; les valeurs lues sont celles "
    "en cache (data_only=True). Fais les calculs toi-même."
)
FONCTIONS_ECRITURE = {"excel_ecrire_cellules", "excel_ajouter_feuille", "excel_creer_classeur"}


# ------------------------------------------------------------- schémas des arguments
class ArgsFichier(BaseModel):
    fichier: str = Field(description="Chemin du classeur relatif au dossier de travail, ex. notes_M2GL.xlsx")


class ArgsLirePlage(ArgsFichier):
    feuille: str = Field(description="Nom exact de la feuille")
    plage: str = Field(description="Plage de cellules, ex. A1:F40")


class Cellule(BaseModel):
    model_config = ConfigDict(coerce_numbers_to_str=True)
    ref: str = Field(description="Référence de la cellule, ex. G2")
    valeur: str = Field(description="Valeur à écrire : nombre (ex. 14.5) ou texte")


class ArgsEcrireCellules(ArgsFichier):
    feuille: str = Field(description="Nom exact de la feuille")
    cellules: list[Cellule] = Field(description="Cellules à écrire, ex. [{ref: G2, valeur: 14.5}]")


class ArgsAjouterFeuille(ArgsFichier):
    nom: str = Field(description="Nom de la nouvelle feuille")
    en_tetes: list[str] = Field(default=[], description="En-têtes de la première ligne")


class DefFeuille(BaseModel):
    nom: str
    en_tetes: list[str] = []


class ArgsCreerClasseur(ArgsFichier):
    feuilles: list[DefFeuille] = Field(description="Feuilles à créer avec leurs en-têtes")
    ecraser: bool = Field(default=False, description="Remplacer le fichier s'il existe déjà")


# ------------------------------------------------------------- utilitaires
REF = re.compile(r"^[A-Z]{1,3}[1-9][0-9]*$")
PLAGE = re.compile(r"^[A-Z]{1,3}[1-9][0-9]*(:[A-Z]{1,3}[1-9][0-9]*)?$")


def convertir(valeur: str):
    """'14.5' -> 14.5, '12' -> 12, '' -> None, sinon texte."""
    if valeur is None or valeur == "":
        return None
    texte = str(valeur).strip()
    try:
        nombre = float(texte.replace(",", "."))
        return int(nombre) if nombre.is_integer() and "." not in texte and "," not in texte else nombre
    except ValueError:
        return texte


def fabrique_excel(config: ExcelData) -> list[BaseTool]:
    racine = racine_absolue(config.root)

    def classeur_existant(fichier: str):
        chemin = chemin_sur(racine, fichier)
        verifier_extension(chemin, EXTENSIONS_EXCEL)
        if not chemin.is_file():
            raise ErreurOutil(f"Fichier introuvable : {fichier}")
        return chemin

    def feuille_de(classeur, nom: str):
        if nom not in classeur.sheetnames:
            raise ErreurOutil(f"Feuille inconnue : {nom}. Feuilles : {', '.join(classeur.sheetnames)}")
        return classeur[nom]

    @tool(args_schema=ArgsFichier)
    @journaliser
    def excel_lister_feuilles(fichier: str) -> str:
        """Liste les feuilles d'un classeur Excel avec leurs dimensions (ex. A1:E26)."""
        classeur = load_workbook(classeur_existant(fichier), read_only=True)
        try:
            infos = [
                {"feuille": f.title, "dimensions": f.calculate_dimension(), "lignes": f.max_row, "colonnes": f.max_column}
                for f in classeur.worksheets
            ]
        finally:
            classeur.close()
        return json.dumps(infos, ensure_ascii=False)

    @tool(args_schema=ArgsLirePlage)
    @journaliser
    def excel_lire_plage(fichier: str, feuille: str, plage: str) -> str:
        """Lit une plage de cellules d'une feuille Excel (ex. A1:F40). Renvoie au plus 500 lignes."""
        plage = plage.upper().replace("$", "")
        if not PLAGE.match(plage):
            raise ErreurOutil(f"Plage invalide : {plage}. Exemple attendu : A1:F40")
        classeur = load_workbook(classeur_existant(fichier), data_only=True, read_only=True)
        try:
            cellules = feuille_de(classeur, feuille)[plage]
            if not isinstance(cellules, tuple):  # une seule cellule
                cellules = ((cellules,),)
            elif cellules and not isinstance(cellules[0], tuple):  # une seule ligne/colonne
                cellules = (cellules,)
            valeurs = [[c.value for c in ligne] for ligne in cellules]
        finally:
            classeur.close()
        tronque = len(valeurs) > MAX_LIGNES
        reponse = {"valeurs": valeurs[:MAX_LIGNES], "note": NOTE_FORMULES}
        if tronque:
            reponse["avertissement"] = f"Résultat tronqué à {MAX_LIGNES} lignes sur {len(valeurs)}."
        return json.dumps(reponse, ensure_ascii=False, default=str)

    @tool(args_schema=ArgsEcrireCellules)
    @journaliser
    def excel_ecrire_cellules(fichier: str, feuille: str, cellules: list) -> str:
        """Écrit des valeurs dans des cellules d'une feuille existante. Action d'écriture."""
        chemin = classeur_existant(fichier)
        classeur = load_workbook(chemin)  # sans data_only pour garder les formules
        f = feuille_de(classeur, feuille)
        n = 0
        for c in cellules:
            ref = (c.ref if hasattr(c, "ref") else c["ref"]).upper()
            val = c.valeur if hasattr(c, "valeur") else c["valeur"]
            if not REF.match(ref):
                raise ErreurOutil(f"Référence de cellule invalide : {ref}")
            f[ref] = convertir(val)
            n += 1
        classeur.save(chemin)
        return f"{n} cellule(s) écrite(s) dans {fichier} / {feuille}."

    @tool(args_schema=ArgsAjouterFeuille)
    @journaliser
    def excel_ajouter_feuille(fichier: str, nom: str, en_tetes: list[str] | None = None) -> str:
        """Ajoute une feuille (avec ses en-têtes) à un classeur existant. Action d'écriture."""
        chemin = classeur_existant(fichier)
        classeur = load_workbook(chemin)
        if nom in classeur.sheetnames:
            raise ErreurOutil(f"La feuille existe déjà : {nom}")
        f = classeur.create_sheet(nom)
        if en_tetes:
            f.append(list(en_tetes))
        classeur.save(chemin)
        return f"Feuille « {nom} » ajoutée à {fichier}."

    @tool(args_schema=ArgsCreerClasseur)
    @journaliser
    def excel_creer_classeur(fichier: str, feuilles: list, ecraser: bool = False) -> str:
        """Crée un nouveau classeur Excel avec des feuilles et leurs en-têtes. Action d'écriture."""
        chemin = chemin_sur(racine, fichier)
        verifier_extension(chemin, EXTENSIONS_EXCEL)
        if chemin.exists() and not ecraser:
            raise ErreurOutil(f"Le fichier existe déjà : {fichier} (mettre ecraser=true pour le remplacer)")
        if not feuilles:
            raise ErreurOutil("Il faut au moins une feuille.")
        classeur = Workbook()
        classeur.remove(classeur.active)
        for d in feuilles:
            nom = d.nom if hasattr(d, "nom") else d["nom"]
            en_tetes = d.en_tetes if hasattr(d, "en_tetes") else d.get("en_tetes", [])
            f = classeur.create_sheet(nom)
            if en_tetes:
                f.append(list(en_tetes))
        chemin.parent.mkdir(parents=True, exist_ok=True)
        classeur.save(chemin)
        return f"Classeur créé : {chemin.relative_to(racine).as_posix()}"

    lecture = [excel_lister_feuilles, excel_lire_plage]
    ecriture = [excel_ecrire_cellules, excel_ajouter_feuille, excel_creer_classeur]
    outils = lecture + (ecriture if config.allow_write else [])
    for t in outils:
        t.metadata = {"ecrit": t.name in FONCTIONS_ECRITURE, "validation": config.human_review}
    return outils
