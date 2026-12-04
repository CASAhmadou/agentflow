import json
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver
from openpyxl import load_workbook

from app.compilateur import compiler, valider
from app.modele import ModeleSimule
from app.moteur import executer
from app.schemas import Workflow

WF_JSON = Path(__file__).resolve().parent.parent / "workflows" / "wf-notes.json"


def workflow(workspace, **agent) -> Workflow:
    data = json.loads(WF_JSON.read_text(encoding="utf-8"))
    for n in data["nodes"]:
        if n["type"] == "excel_tool":
            n["data"]["root"] = str(workspace / "data")
        if n["type"] == "fs_tool":
            n["data"]["root"] = str(workspace)
        if n["type"] == "agent":
            n["data"].update({"provider": "simule", **agent})
    return Workflow.model_validate(data)


def appel(id_, nom, **args):
    return AIMessage("", tool_calls=[{"id": id_, "name": nom, "args": args}])


class Collecte:
    def __init__(self):
        self.evenements = []

    def __call__(self, type_, donnees):
        self.evenements.append((type_, donnees))

    def types(self):
        return [t for t, _ in self.evenements]


# ------------------------------------------------------------------ validation
def test_workflow_exemple_valide(workspace):
    assert valider(workflow(workspace)) == []


def test_erreurs_par_bloc(workspace):
    wf = workflow(workspace)
    wf.edges = [e for e in wf.edges if e.source != "fs"]      # outil non relié
    wf.noeud("excel").data.root = str(workspace / "inexistant")
    wf.noeud("agent").data.provider = "google_genai"
    wf.noeud("agent").data.model = ""                        # agent sans modèle
    erreurs = {(e.node_id, e.message.split(" :")[0]) for e in valider(wf)}
    assert ("fs", "Outil non relié à la poignée « outils » de l'Agent") in erreurs
    assert ("excel", "Dossier inexistant") in erreurs
    assert ("agent", "Agent sans modèle") in erreurs


def test_un_seul_agent(workspace):
    data = workflow(workspace).model_dump()
    data["nodes"].append({"id": "agent2", "type": "agent", "data": {"provider": "simule"}})
    assert any("exactement un bloc Agent" in e.message for e in valider(Workflow.model_validate(data)))


def test_type_de_bloc_inconnu():
    with pytest.raises(Exception):
        Workflow.model_validate({"id": "x", "nodes": [{"id": "a", "type": "inconnu"}]})


def test_champs_react_flow_ignores(workspace):
    data = workflow(workspace).model_dump()
    data["nodes"][0].update({"selected": True, "measured": {"width": 100, "height": 40}})
    assert Workflow.model_validate(data).nodes[0].id == "in"


def test_compiler_refuse_workflow_invalide(workspace):
    wf = workflow(workspace)
    wf.edges = []
    with pytest.raises(ValueError, match="Workflow invalide"):
        compiler(wf, MemorySaver(), ModeleSimule(reponses=[]))


def test_outils_lies_selon_les_blocs(workspace):
    wf = workflow(workspace)
    wf.noeud("fs").data.allow_write = False
    agent = compiler(wf, MemorySaver(), ModeleSimule(reponses=[]))
    assert agent.outil_vers_bloc["excel_creer_classeur"] == "excel"
    assert agent.outil_vers_bloc["fs_lister"] == "fs"
    assert "fs_deplacer" not in agent.outil_vers_bloc
    assert set(agent.graphe.get_graph().nodes) >= {"modele", "validation", "outils"}


# ------------------------------------------------------------------ bout en bout (modèle simulé)
def test_scenario_complet_avec_validations(workspace):
    sim = ModeleSimule(reponses=[
        appel("1", "excel_lire_plage", fichier="notes_M2GL.xlsx", feuille="Agents IA", plage="A1:E3"),
        appel("2", "excel_creer_classeur", fichier="resultats.xlsx",
              feuilles=[{"nom": "Classement", "en_tetes": ["Rang", "Nom", "Moyenne"]}]),
        appel("3", "fs_creer_dossier", dossier="archives"),
        appel("4", "fs_deplacer", source="data/notes_M2GL.xlsx", destination="archives"),
        AIMessage("Résumé : resultats.xlsx créé, notes_M2GL.xlsx rangé dans archives."),
    ])
    agent = compiler(workflow(workspace), MemorySaver(), sim)
    ev = Collecte()

    statut = executer(agent, "t", ev, message="Fais le scénario")
    assert statut == "en_attente"
    assert ev.types()[:3] == ["node_start", "tool_call", "node_start"]
    assert ("tool_result" in ev.types()) and not (workspace / "data" / "resultats.xlsx").exists()

    for _ in range(3):  # trois écritures -> trois validations
        statut = executer(agent, "t", ev, decision={"approuve": True})
    assert statut == "termine"
    assert (workspace / "data" / "resultats.xlsx").is_file()
    assert (workspace / "archives" / "notes_M2GL.xlsx").is_file()
    assert ev.types().count("interrupt") == 3
    assert ev.evenements[-2] == ("message", {"contenu": "Résumé : resultats.xlsx créé, notes_M2GL.xlsx rangé dans archives.",
                                             "node": "out"})
    assert ev.types()[-1] == "end"


def test_refus_n_execute_pas_l_ecriture(workspace):
    sim = ModeleSimule(reponses=[
        appel("1", "fs_creer_dossier", dossier="archives"),
        AIMessage("D'accord, je n'ai rien créé."),
    ])
    agent = compiler(workflow(workspace), MemorySaver(), sim)
    ev = Collecte()
    assert executer(agent, "t", ev, message="Crée archives") == "en_attente"
    assert executer(agent, "t", ev, decision={"approuve": False, "commentaire": "pas maintenant"}) == "termine"
    assert not (workspace / "archives").exists()
    messages = agent.graphe.get_state(agent.config("t")).values["messages"]
    assert "refusée par l'utilisateur : pas maintenant" in messages[2].content


def test_sans_validation_humaine(workspace):
    wf = workflow(workspace)
    wf.noeud("fs").data.human_review = False
    sim = ModeleSimule(reponses=[appel("1", "fs_creer_dossier", dossier="archives"), AIMessage("Fait.")])
    agent = compiler(wf, MemorySaver(), sim)
    assert executer(agent, "t", Collecte(), message="go") == "termine"
    assert (workspace / "archives").is_dir()


def test_limite_iterations(workspace):
    boucle = [appel(str(i), "fs_lister", dossier=".") for i in range(20)]
    agent = compiler(workflow(workspace, max_iterations=2), MemorySaver(), ModeleSimule(reponses=boucle))
    ev = Collecte()
    assert executer(agent, "t", ev, message="go") == "erreur"
    assert "itérations" in ev.evenements[-2][1]["message"]


def test_resultats_moyenne_ecrits(workspace):
    sim = ModeleSimule(reponses=[
        appel("1", "excel_ecrire_cellules", fichier="notes_M2GL.xlsx", feuille="Agents IA",
              cellules=[{"ref": "F1", "valeur": "Moyenne"}, {"ref": "F2", "valeur": 13.9}]),
        AIMessage("Colonne ajoutée."),
    ])
    agent = compiler(workflow(workspace), MemorySaver(), sim)
    executer(agent, "t", Collecte(), message="go")
    executer(agent, "t", Collecte(), decision={"approuve": True})
    f = load_workbook(workspace / "data" / "notes_M2GL.xlsx")["Agents IA"]
    assert (f["F1"].value, f["F2"].value) == ("Moyenne", 13.9)
