"""Démo de la Partie 1 : exécute un workflow JSON écrit à la main, dans le terminal.

    uv run python scenario.py                       (workflow et demande par défaut)
    uv run python scenario.py workflows/wf-notes.json "Ta demande"
"""
import json
import sqlite3
import sys
import uuid
from pathlib import Path

from dotenv import load_dotenv
from langgraph.checkpoint.sqlite import SqliteSaver

from app.compilateur import compiler
from app.moteur import executer
from app.schemas import Workflow

DEMANDE = (
    "Calcule la moyenne de chaque étudiant, ajoute une colonne Moyenne, crée resultats.xlsx "
    "avec le classement, puis range les anciens fichiers dans un dossier archives"
)


def afficher(evenement: str, donnees: dict) -> None:
    if evenement == "node_start":
        print(f"  ● {donnees['node']} ({donnees['etape']})")
    elif evenement == "tool_call":
        print(f"  → {donnees['outil']}({json.dumps(donnees['arguments'], ensure_ascii=False)[:300]})")
    elif evenement == "tool_result":
        print(f"  ← {donnees['resultat'][:300]}")
    elif evenement == "message":
        print(f"\nAgent :\n{donnees['contenu']}\n")
    elif evenement == "error":
        print(f"\n✗ {donnees['message']}")


def main() -> None:
    load_dotenv()
    chemin = sys.argv[1] if len(sys.argv) > 1 else "workflows/wf-notes.json"
    demande = sys.argv[2] if len(sys.argv) > 2 else DEMANDE
    wf = Workflow.model_validate_json(Path(chemin).read_text(encoding="utf-8"))

    checkpointer = SqliteSaver(sqlite3.connect("checkpoints.db", check_same_thread=False))
    checkpointer.setup()
    agent = compiler(wf, checkpointer)
    thread_id = f"cli-{uuid.uuid4().hex[:8]}"
    contexte = {"workflow_id": wf.id, "run_id": thread_id}
    print(f"Workflow « {wf.name} » — exécution {thread_id}\nToi : {demande}\n")

    statut = executer(agent, thread_id, afficher, message=demande, contexte=contexte)
    while statut == "en_attente":
        etat = agent.graphe.get_state(agent.config(thread_id))
        for itr in etat.interrupts:
            print("\n⚠ Validation demandée :")
            for a in itr.value["actions"]:
                print(f"   {a['outil']} {json.dumps(a['arguments'], ensure_ascii=False)[:400]}")
        ok = input("Approuver ? (o/n) ").strip().lower() == "o"
        commentaire = "" if ok else input("Motif du refus (facultatif) : ").strip()
        statut = executer(agent, thread_id, afficher,
                          decision={"approuve": ok, "commentaire": commentaire}, contexte=contexte)
    print(f"Statut : {statut}")


if __name__ == "__main__":
    main()
