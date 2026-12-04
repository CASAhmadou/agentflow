"""Calcule les moyennes attendues en Python et les compare à resultats.xlsx produit par l'agent.

    uv run python verifier.py                 (affiche le classement attendu)
    uv run python verifier.py chemin/resultats.xlsx
"""
import sys
from pathlib import Path

from openpyxl import load_workbook

ICI = Path(__file__).resolve().parent


def moyennes_attendues(chemin=ICI / "donnees_initiales" / "notes_M2GL.xlsx"):
    wb = load_workbook(chemin, data_only=True, read_only=True)
    infos = list(wb["Infos"].iter_rows(min_row=5, values_only=True))
    coefs = {feuille: coef for _, coef, feuille in infos if feuille}
    etudiants, total = {}, sum(coefs.values())
    for feuille, coef in coefs.items():
        for mat, prenom, nom, cc, exam in wb[feuille].iter_rows(min_row=2, values_only=True):
            if not mat:
                continue
            note = 0.4 * (cc if isinstance(cc, (int, float)) else 0) + 0.6 * (exam if isinstance(exam, (int, float)) else 0)
            e = etudiants.setdefault(mat, {"nom": f"{prenom} {nom}", "somme": 0})
            e["somme"] += coef * note
    classement = sorted(((mat, e["nom"], round(e["somme"] / total, 2)) for mat, e in etudiants.items()),
                        key=lambda x: -x[2])
    return classement


def main():
    attendu = moyennes_attendues()
    print("Classement attendu (40 % CC + 60 % Examen, ABS = 0, moyenne pondérée par les coefficients) :")
    for rang, (mat, nom, moy) in enumerate(attendu, 1):
        print(f"{rang:>2}. {mat}  {nom:<22} {moy:5.2f}")

    if len(sys.argv) > 1:
        wb = load_workbook(sys.argv[1], data_only=True)
        valeurs = [v for f in wb.worksheets for ligne in f.iter_rows(values_only=True) for v in ligne]
        trouves = {round(v, 2) for v in valeurs if isinstance(v, (int, float))}
        manquants = [(mat, nom, moy) for mat, nom, moy in attendu if moy not in trouves]
        print(f"\nMoyennes retrouvées dans {sys.argv[1]} : {len(attendu) - len(manquants)}/{len(attendu)}")
        for mat, nom, moy in manquants:
            print(f"  ✗ {mat} {nom} : attendu {moy}")


if __name__ == "__main__":
    main()
