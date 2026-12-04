import json
import time

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

import app.api as api
from app.compilateur import compiler as vrai_compiler
from app.modele import ModeleSimule
from tests.test_compilateur import appel, workflow


@pytest.fixture
def client(workspace, monkeypatch):
    reponses = [appel("1", "fs_creer_dossier", dossier="archives"), AIMessage("Dossier archives créé.")]
    monkeypatch.setattr(api, "compiler",
                        lambda wf, cp: vrai_compiler(wf, cp, ModeleSimule(reponses=list(reponses))))
    with TestClient(api.app) as c:
        yield c


def attendre(client, run_id, statut, delai=5):
    fin = time.time() + delai
    while time.time() < fin:
        r = client.get(f"/runs/{run_id}").json()
        if r["statut"] == statut:
            return r
        time.sleep(0.05)
    raise AssertionError(f"statut {statut} non atteint : {r['statut']}")


def test_parcours_api(client, workspace):
    wf = workflow(workspace).model_dump(mode="json")
    wf["id"] = f"wf-{time.time_ns()}"
    assert client.post("/workflows", json=wf).status_code == 201
    assert client.post("/workflows", json=wf).status_code == 409
    assert client.get(f"/workflows/{wf['id']}").json()["name"] == "Rapport de notes M2GL"
    assert client.post(f"/workflows/{wf['id']}/validate").json() == []

    r = client.post(f"/workflows/{wf['id']}/runs", json={"message": "Crée archives"})
    run_id = r.json()["run_id"]
    etat = attendre(client, run_id, "en_attente")
    assert any(e["type"] == "interrupt" for e in etat["evenements"])

    assert client.post(f"/runs/{run_id}/decision", json={"approuve": True}).status_code == 200
    attendre(client, run_id, "termine")
    assert (workspace / "archives").is_dir()

    flux = client.get(f"/runs/{run_id}/events").text
    types = [l.split(": ", 1)[1] for l in flux.splitlines() if l.startswith("event: ")]
    assert types[0] == "node_start" and "tool_call" in types and "interrupt" in types
    assert types[-2:] == ["message", "end"]
    assert client.get(f"/workflows/{wf['id']}/runs").json()[0]["statut"] == "termine"


def test_validation_api_renvoie_erreurs(client, workspace):
    wf = workflow(workspace).model_dump(mode="json")
    wf["id"] = f"wf-{time.time_ns()}"
    wf["edges"] = []
    client.put(f"/workflows/{wf['id']}", json=wf)
    erreurs = client.post(f"/workflows/{wf['id']}/validate").json()
    assert {e["node_id"] for e in erreurs} >= {"agent", "excel", "fs"}
    assert client.post(f"/workflows/{wf['id']}/runs", json={"message": "x"}).status_code == 422


def test_decision_sans_attente(client, workspace):
    assert client.post("/runs/inconnu/decision", json={"approuve": True}).status_code == 404
