import json

import pytest
from openpyxl import load_workbook

from app.outils.excel import fabrique_excel
from app.outils.fichiers import fabrique_fs
from app.schemas import ExcelData, FsData

MALVEILLANTS = ["../secret.txt", "../../secret.txt", "data/../../secret.txt", "/etc/passwd", "C:\\Windows\\win.ini"]


@pytest.fixture
def excel(workspace):
    return {t.name: t for t in fabrique_excel(ExcelData(root=str(workspace / "data")))}


@pytest.fixture
def fs(workspace):
    return {t.name: t for t in fabrique_fs(FsData(root=str(workspace)))}


# ------------------------------------------------------------------ Tool01 Excel
def test_lister_feuilles(excel):
    infos = json.loads(excel["excel_lister_feuilles"].invoke({"fichier": "notes_M2GL.xlsx"}))
    assert [f["feuille"] for f in infos][:2] == ["Infos", "Agents IA"]
    assert infos[1]["dimensions"] == "A1:E26"


def test_lire_plage(excel):
    r = json.loads(excel["excel_lire_plage"].invoke(
        {"fichier": "notes_M2GL.xlsx", "feuille": "Agents IA", "plage": "A1:E3"}))
    assert r["valeurs"][1] == ["ISI-M2GL-001", "Awa", "Diop", 13, 14.5]
    assert "data_only" in r["note"]


def test_lire_plage_limite_500_lignes(excel, workspace):
    from openpyxl import Workbook
    wb = Workbook()
    wb.active.title = "Grand"
    for i in range(600):
        wb.active.append([i])
    wb.save(workspace / "data" / "grand.xlsx")
    r = json.loads(excel["excel_lire_plage"].invoke(
        {"fichier": "grand.xlsx", "feuille": "Grand", "plage": "A1:A1000"}))
    assert len(r["valeurs"]) == 500 and "tronqué" in r["avertissement"]


def test_erreurs_lisibles(excel):
    r = excel["excel_lire_plage"].invoke({"fichier": "notes_M2GL.xlsx", "feuille": "Maths2", "plage": "A1:B2"})
    assert r.startswith("Erreur : Feuille inconnue : Maths2")
    assert "introuvable" in excel["excel_lister_feuilles"].invoke({"fichier": "absent.xlsx"})
    assert "Plage invalide" in excel["excel_lire_plage"].invoke(
        {"fichier": "notes_M2GL.xlsx", "feuille": "Infos", "plage": "A1;Z"})


def test_ecrire_cellules(excel, workspace):
    r = excel["excel_ecrire_cellules"].invoke({
        "fichier": "notes_M2GL.xlsx", "feuille": "Agents IA",
        "cellules": [{"ref": "F1", "valeur": "Moyenne"}, {"ref": "F2", "valeur": 13.9}, {"ref": "F3", "valeur": "9,8"}]})
    assert r.startswith("3 cellule")
    f = load_workbook(workspace / "data" / "notes_M2GL.xlsx")["Agents IA"]
    assert (f["F1"].value, f["F2"].value, f["F3"].value) == ("Moyenne", 13.9, 9.8)


def test_creer_classeur_et_ajouter_feuille(excel, workspace):
    r = excel["excel_creer_classeur"].invoke(
        {"fichier": "resultats.xlsx", "feuilles": [{"nom": "Classement", "en_tetes": ["Rang", "Nom", "Moyenne"]}]})
    assert "resultats.xlsx" in r
    assert "existe déjà" in excel["excel_creer_classeur"].invoke(
        {"fichier": "resultats.xlsx", "feuilles": [{"nom": "X"}]})
    excel["excel_ajouter_feuille"].invoke({"fichier": "resultats.xlsx", "nom": "Stats", "en_tetes": ["Indicateur"]})
    wb = load_workbook(workspace / "data" / "resultats.xlsx")
    assert wb.sheetnames == ["Classement", "Stats"]
    assert [c.value for c in wb["Classement"][1]] == ["Rang", "Nom", "Moyenne"]


def test_excel_lecture_seule_sans_fonctions_ecriture(workspace):
    noms = {t.name for t in fabrique_excel(ExcelData(root=str(workspace / "data"), allow_write=False))}
    assert noms == {"excel_lister_feuilles", "excel_lire_plage"}


@pytest.mark.parametrize("chemin", MALVEILLANTS)
def test_excel_bac_a_sable(excel, chemin):
    r = excel["excel_lister_feuilles"].invoke({"fichier": chemin})
    assert r.startswith("Erreur")


def test_excel_extension_refusee(excel):
    assert "Extension non autorisée" in excel["excel_creer_classeur"].invoke(
        {"fichier": "rapport.txt", "feuilles": [{"nom": "A"}]})


# ------------------------------------------------------------------ Tool02 fichiers
def test_fs_lister(fs):
    r = json.loads(fs["fs_lister"].invoke({"dossier": "data", "motif": "*.xlsx"}))
    assert r["entrees"][0]["nom"] == "data/notes_M2GL.xlsx"


def test_fs_ecrire_lire(fs):
    fs["fs_ecrire_texte"].invoke({"fichier": "notes/rapport.txt", "contenu": "Bonjour"})
    assert fs["fs_lire_texte"].invoke({"fichier": "notes/rapport.txt"}) == "Bonjour"


def test_fs_lire_binaire_message_clair(fs):
    assert "pas un fichier texte" in fs["fs_lire_texte"].invoke({"fichier": "data/notes_M2GL.xlsx"})


def test_fs_lire_limite_20ko(fs, workspace):
    (workspace / "gros.txt").write_text("a" * 30000, encoding="utf-8")
    r = fs["fs_lire_texte"].invoke({"fichier": "gros.txt"})
    assert r.endswith("[... tronqué à 20 Ko]") and len(r) < 21000


def test_fs_creer_dossier_et_deplacer(fs, workspace):
    fs["fs_creer_dossier"].invoke({"dossier": "archives"})
    r = fs["fs_deplacer"].invoke({"source": "data/notes_M2GL.xlsx", "destination": "archives"})
    assert r == "Déplacé : data/notes_M2GL.xlsx -> archives/notes_M2GL.xlsx"
    assert (workspace / "archives" / "notes_M2GL.xlsx").is_file()


def test_fs_deplacer_vers_dossier_absent(fs):
    assert "crée-le d'abord" in fs["fs_deplacer"].invoke({"source": "data/notes_M2GL.xlsx", "destination": "x/y.xlsx"})


@pytest.mark.parametrize("chemin", MALVEILLANTS)
def test_fs_bac_a_sable(fs, chemin):
    assert fs["fs_lire_texte"].invoke({"fichier": chemin}).startswith("Erreur")
    assert fs["fs_lister"].invoke({"dossier": chemin}).startswith("Erreur")
    assert fs["fs_ecrire_texte"].invoke({"fichier": chemin, "contenu": "x"}).startswith("Erreur")


def test_fs_deplacer_hors_bac_a_sable(fs, workspace):
    assert fs["fs_deplacer"].invoke({"source": "data/notes_M2GL.xlsx", "destination": "../"}).startswith("Erreur")
    assert (workspace / "data" / "notes_M2GL.xlsx").is_file()


def test_fs_lien_symbolique_hors_racine(fs, workspace):
    lien = workspace / "lien.txt"
    try:
        lien.symlink_to(workspace.parent / "secret.txt")
    except OSError:
        pytest.skip("Liens symboliques non disponibles")
    assert "hors du dossier" in fs["fs_lire_texte"].invoke({"fichier": "lien.txt"})


def test_fs_extension_refusee(fs):
    assert "Extension non autorisée" in fs["fs_ecrire_texte"].invoke({"fichier": "script.py", "contenu": "x"})


def test_fs_droits(workspace):
    lecture = {t.name for t in fabrique_fs(FsData(root=str(workspace), allow_write=False))}
    assert lecture == {"fs_lister", "fs_lire_texte"}
    defaut = {t.name for t in fabrique_fs(FsData(root=str(workspace)))}
    assert "fs_supprimer" not in defaut
    avec_suppr = {t.name for t in fabrique_fs(FsData(root=str(workspace), allow_delete=True))}
    assert "fs_supprimer" in avec_suppr


def test_metadata_ecriture(workspace):
    outils = {t.name: t for t in fabrique_fs(FsData(root=str(workspace)))}
    assert outils["fs_deplacer"].metadata == {"ecrit": True, "validation": True}
    assert outils["fs_lister"].metadata["ecrit"] is False
