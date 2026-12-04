"""API FastAPI d'AgentFlow : workflows, validation, exécutions en flux (SSE), décisions."""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import threading
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import BaseModel

from app.compilateur import AgentCompile, compiler, valider
from app.db import RunDB, Session, WorkflowDB, init_db, maintenant
from app.moteur import executer
from app.schemas import ErreurValidation, Workflow
from app.securite import BASE_DIR

load_dotenv()

CHECKPOINTS = os.getenv("AGENTFLOW_CHECKPOINTS", str(BASE_DIR / "checkpoints.db"))
checkpointer = SqliteSaver(sqlite3.connect(CHECKPOINTS, check_same_thread=False))


@dataclass
class Execution:
    """État en mémoire d'une exécution (événements diffusés par SSE)."""
    run_id: str
    workflow_id: str
    thread_id: str
    agent: AgentCompile | None = None
    evenements: list = field(default_factory=list)
    statut: str = "en_cours"
    verrou: threading.Lock = field(default_factory=threading.Lock)


EXECUTIONS: dict[str, Execution] = {}


@asynccontextmanager
async def cycle_de_vie(app: FastAPI):
    init_db()
    checkpointer.setup()
    yield


app = FastAPI(title="AgentFlow API", version="0.1.0", lifespan=cycle_de_vie)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ------------------------------------------------------------------ workflows
def charger_workflow(workflow_id: str) -> Workflow:
    with Session() as s:
        ligne = s.get(WorkflowDB, workflow_id)
        if not ligne:
            raise HTTPException(404, f"Workflow introuvable : {workflow_id}")
        return Workflow.model_validate(ligne.contenu)


@app.post("/workflows", status_code=201)
def creer_workflow(wf: Workflow) -> Workflow:
    with Session() as s:
        if s.get(WorkflowDB, wf.id):
            raise HTTPException(409, f"Le workflow {wf.id} existe déjà (utiliser PUT)")
        s.add(WorkflowDB(id=wf.id, name=wf.name, contenu=wf.model_dump(mode="json")))
        s.commit()
    return wf


@app.get("/workflows")
def lister_workflows() -> list[dict]:
    with Session() as s:
        return [{"id": w.id, "name": w.name, "modifie_le": w.modifie_le} for w in s.query(WorkflowDB).all()]


@app.get("/workflows/{workflow_id}")
def lire_workflow(workflow_id: str) -> Workflow:
    return charger_workflow(workflow_id)


@app.put("/workflows/{workflow_id}")
def enregistrer_workflow(workflow_id: str, wf: Workflow) -> Workflow:
    if wf.id != workflow_id:
        raise HTTPException(400, "L'id du corps ne correspond pas à l'URL")
    with Session() as s:
        ligne = s.get(WorkflowDB, workflow_id)
        if ligne:
            ligne.name, ligne.contenu = wf.name, wf.model_dump(mode="json")
        else:
            s.add(WorkflowDB(id=wf.id, name=wf.name, contenu=wf.model_dump(mode="json")))
        s.commit()
    return wf


@app.post("/workflows/{workflow_id}/validate")
def valider_workflow(workflow_id: str) -> list[ErreurValidation]:
    return valider(charger_workflow(workflow_id))


# ------------------------------------------------------------------ exécutions
class DemandeRun(BaseModel):
    message: str
    thread_id: str | None = None  # pour poursuivre une conversation (mémoire on)


class Decision(BaseModel):
    approuve: bool
    commentaire: str = ""


def _enregistrer(ex: Execution, termine: bool = False) -> None:
    with Session() as s:
        ligne = s.get(RunDB, ex.run_id)
        ligne.statut = ex.statut
        ligne.evenements = list(ex.evenements)
        if termine:
            ligne.termine_le = maintenant()
        s.commit()


def _lancer(ex: Execution, message: str | None = None, decision: dict | None = None) -> None:
    def emettre(type_: str, donnees: dict) -> None:
        with ex.verrou:
            ex.evenements.append({"type": type_, "data": donnees})

    def travail():
        statut = executer(ex.agent, ex.thread_id, emettre, message=message, decision=decision,
                          contexte={"workflow_id": ex.workflow_id, "run_id": ex.run_id})
        ex.statut = statut
        _enregistrer(ex, termine=statut != "en_attente")

    threading.Thread(target=travail, daemon=True).start()


@app.post("/workflows/{workflow_id}/runs", status_code=201)
def demarrer_run(workflow_id: str, demande: DemandeRun) -> dict:
    wf = charger_workflow(workflow_id)
    erreurs = valider(wf)
    if erreurs:
        raise HTTPException(422, [e.model_dump() for e in erreurs])
    agent = compiler(wf, checkpointer)
    run_id = uuid.uuid4().hex[:12]
    # Mémoire on : on reprend la conversation (thread_id) ; off : un fil neuf par exécution.
    thread_id = demande.thread_id if (agent.memoire and demande.thread_id) else f"{workflow_id}-{run_id}"
    ex = Execution(run_id=run_id, workflow_id=workflow_id, thread_id=thread_id, agent=agent)
    EXECUTIONS[run_id] = ex
    with Session() as s:
        s.add(RunDB(id=run_id, workflow_id=workflow_id, thread_id=thread_id, message=demande.message))
        s.commit()
    _lancer(ex, message=demande.message)
    return {"run_id": run_id, "thread_id": thread_id}


def _execution(run_id: str) -> Execution:
    ex = EXECUTIONS.get(run_id)
    if ex:
        return ex
    # Après un redémarrage du serveur : on recompile, le checkpointer garde l'état.
    with Session() as s:
        ligne = s.get(RunDB, run_id)
        if not ligne:
            raise HTTPException(404, f"Exécution introuvable : {run_id}")
        ex = Execution(run_id=run_id, workflow_id=ligne.workflow_id, thread_id=ligne.thread_id,
                       evenements=list(ligne.evenements), statut=ligne.statut)
    ex.agent = compiler(charger_workflow(ex.workflow_id), checkpointer)
    EXECUTIONS[run_id] = ex
    return ex


@app.get("/runs/{run_id}/events")
async def flux_evenements(run_id: str):
    ex = _execution(run_id)

    async def generer():
        i = 0
        while True:
            with ex.verrou:
                nouveaux = ex.evenements[i:]
            for ev in nouveaux:
                yield f"event: {ev['type']}\ndata: {json.dumps(ev['data'], ensure_ascii=False, default=str)}\n\n"
                if ev["type"] == "end":
                    return
            i += len(nouveaux)
            if not nouveaux:
                yield ": attente\n\n"  # maintient la connexion pendant une validation humaine
                await asyncio.sleep(0.3)

    return StreamingResponse(generer(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/runs/{run_id}/decision")
def decider(run_id: str, decision: Decision) -> dict:
    ex = _execution(run_id)
    if ex.statut != "en_attente":
        raise HTTPException(409, f"Aucune action en attente (statut : {ex.statut})")
    ex.statut = "en_cours"
    with ex.verrou:
        ex.evenements.append({"type": "decision", "data": decision.model_dump()})
    _lancer(ex, decision=decision.model_dump())
    return {"run_id": run_id, "statut": "en_cours"}


@app.get("/runs/{run_id}")
def lire_run(run_id: str) -> dict:
    ex = _execution(run_id)
    return {"run_id": run_id, "workflow_id": ex.workflow_id, "thread_id": ex.thread_id,
            "statut": ex.statut, "evenements": ex.evenements}


@app.get("/workflows/{workflow_id}/runs")
def historique(workflow_id: str) -> list[dict]:
    with Session() as s:
        lignes = s.query(RunDB).filter_by(workflow_id=workflow_id).order_by(RunDB.cree_le.desc()).all()
        return [{"run_id": r.id, "message": r.message, "statut": r.statut, "thread_id": r.thread_id,
                 "cree_le": r.cree_le, "termine_le": r.termine_le} for r in lignes]
