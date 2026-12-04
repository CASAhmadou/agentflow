"""Exécution en flux : traduit les mises à jour LangGraph en événements pour le front."""
from __future__ import annotations

from typing import Callable

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from app.compilateur import AgentCompile, texte_message
from app.securite import contexte_execution

Emettre = Callable[[str, dict], None]


def _bloc_du_noeud(agent: AgentCompile, noeud: str, update: dict | None = None) -> list[str]:
    if noeud in ("modele", "validation"):
        return [agent.agent_id]
    if noeud == "outils" and update:
        return sorted({agent.outil_vers_bloc.get(m.name, "") for m in update.get("messages", [])
                       if isinstance(m, ToolMessage)} - {""})
    return []


def executer(
    agent: AgentCompile,
    thread_id: str,
    emettre: Emettre,
    message: str | None = None,
    decision: dict | None = None,
    contexte: dict | None = None,
) -> str:
    """Lance (message) ou reprend (decision) une exécution. Renvoie le statut final :
    'termine', 'en_attente' (validation humaine) ou 'erreur'."""
    jeton = contexte_execution.set(contexte or {})
    try:
        entree = Command(resume=decision) if decision is not None else {"messages": [HumanMessage(message)]}
        en_attente = False
        dernier_texte = ""
        for mode, chunk in agent.graphe.stream(entree, agent.config(thread_id), stream_mode=["tasks", "updates"]):
            if mode == "tasks":
                # Début d'une tâche : le bloc correspondant s'allume.
                if "input" in chunk and "result" not in chunk and chunk.get("name") in ("modele", "validation"):
                    emettre("node_start", {"node": agent.agent_id, "etape": chunk["name"]})
                elif "input" in chunk and chunk.get("name") == "outils":
                    appels = chunk["input"]["messages"][-1].tool_calls if chunk["input"].get("messages") else []
                    blocs = sorted({agent.outil_vers_bloc.get(a["name"], "") for a in appels} - {""})
                    for b in blocs:
                        emettre("node_start", {"node": b, "etape": "outils"})
                continue

            for noeud, update in chunk.items():
                if noeud == "__interrupt__":
                    en_attente = True
                    for itr in update:
                        emettre("interrupt", itr.value)
                    continue
                for m in (update or {}).get("messages", []):
                    if isinstance(m, AIMessage):
                        for appel in m.tool_calls:
                            emettre("tool_call", {"id": appel["id"], "outil": appel["name"],
                                                  "arguments": appel["args"],
                                                  "bloc": agent.outil_vers_bloc.get(appel["name"])})
                        texte = texte_message(m)
                        if texte and not m.tool_calls:
                            dernier_texte = texte
                    elif isinstance(m, ToolMessage):
                        emettre("tool_result", {"id": m.tool_call_id, "outil": m.name,
                                                "resultat": str(m.content)[:4000],
                                                "bloc": agent.outil_vers_bloc.get(m.name)})
        if en_attente:
            return "en_attente"
        if dernier_texte:
            emettre("message", {"contenu": dernier_texte, "node": agent.sortie_id})
        emettre("end", {"statut": "termine"})
        return "termine"
    except GraphRecursionError:
        emettre("error", {"message": f"Nombre maximal d'itérations atteint ({agent.max_iterations})."})
        emettre("end", {"statut": "erreur"})
        return "erreur"
    except Exception as e:
        emettre("error", {"message": f"{type(e).__name__} : {e}"})
        emettre("end", {"statut": "erreur"})
        return "erreur"
    finally:
        contexte_execution.reset(jeton)
