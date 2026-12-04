"""Compilateur : workflow JSON -> agent LangGraph exécutable."""
from __future__ import annotations

from dataclasses import dataclass, field

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import interrupt

from app.modele import creer_modele
from app.outils.excel import fabrique_excel
from app.outils.fichiers import fabrique_fs
from app.schemas import TYPES_OUTILS, ErreurValidation, Workflow
from app.securite import racine_absolue

FABRIQUES = {"excel_tool": fabrique_excel, "fs_tool": fabrique_fs}

CONSIGNES_OUTILS = (
    "\n\nRègles d'utilisation des outils : lis toujours les données avant de les modifier ; "
    "fais les calculs avec soin et vérifie-les ; les chemins sont relatifs au dossier de "
    "chaque outil ; si une action est refusée par l'utilisateur, n'insiste pas et propose "
    "une autre solution ; termine par un résumé des fichiers créés, modifiés ou déplacés."
)


# ------------------------------------------------------------------ validation
def valider(wf: Workflow) -> list[ErreurValidation]:
    """Renvoie la liste des erreurs par bloc (vide si le workflow est correct)."""
    erreurs: list[ErreurValidation] = []

    def err(node_id, message):
        erreurs.append(ErreurValidation(node_id=node_id, message=message))

    ids = [n.id for n in wf.nodes]
    for i in {i for i in ids if ids.count(i) > 1}:
        err(i, "Identifiant de bloc en double")
    for e in wf.edges:
        for bout in (e.source, e.target):
            if bout not in ids:
                err(None, f"Connexion vers un bloc inexistant : {bout}")

    agents = wf.noeuds("agent")
    if len(agents) != 1:
        err(None, f"Il faut exactement un bloc Agent (trouvé : {len(agents)})")
    agent = agents[0] if agents else None

    if len(wf.noeuds("input")) != 1:
        err(None, "Il faut exactement un bloc Entrée")
    if len(wf.noeuds("output")) != 1:
        err(None, "Il faut exactement un bloc Sortie")

    if agent:
        if agent.data.provider != "simule" and not agent.data.model:
            err(agent.id, "Agent sans modèle")
        if not any(n.type == "input" for n in wf.relies_a(agent.id)):
            err(agent.id, "L'Entrée n'est pas reliée à l'Agent")
        if not any(e.source == agent.id and (o := wf.noeud(e.target)) and o.type == "output" for e in wf.edges):
            err(agent.id, "L'Agent n'est pas relié à la Sortie")
        outils_relies = {n.id for n in wf.relies_a(agent.id, poignee="tools")}
    else:
        outils_relies = set()

    for n in wf.nodes:
        if n.type in TYPES_OUTILS:
            if n.id not in outils_relies:
                err(n.id, "Outil non relié à la poignée « outils » de l'Agent")
            if not racine_absolue(n.data.root).is_dir():
                err(n.id, f"Dossier inexistant : {n.data.root}")
    return erreurs


# ------------------------------------------------------------------ compilation
@dataclass
class AgentCompile:
    graphe: object
    agent_id: str
    sortie_id: str | None
    max_iterations: int
    memoire: bool
    outil_vers_bloc: dict[str, str] = field(default_factory=dict)

    def config(self, thread_id: str) -> dict:
        # 3 nœuds par tour (modèle, validation, outils) + le dernier appel au modèle
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": 3 * self.max_iterations + 2}


def texte_message(message) -> str:
    """Le contenu Gemini peut être une liste de morceaux : on garde le texte."""
    contenu = message.content
    if isinstance(contenu, list):
        return "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in contenu)
    return contenu or ""


def compiler(wf: Workflow, checkpointer, modele_simule: BaseChatModel | None = None) -> AgentCompile:
    erreurs = valider(wf)
    if erreurs:
        raise ValueError("Workflow invalide : " + " ; ".join(e.message for e in erreurs))

    agent = wf.noeud_unique("agent")
    outils, outil_vers_bloc = [], {}
    for n in wf.relies_a(agent.id, poignee="tools"):
        for o in FABRIQUES[n.type](n.data):
            if o.name in outil_vers_bloc:
                raise ValueError(f"Deux blocs fournissent le même outil : {o.name}")
            outils.append(o)
            outil_vers_bloc[o.name] = n.id

    a_valider = {o.name for o in outils if o.metadata.get("ecrit") and o.metadata.get("validation")}
    modele = creer_modele(agent.data, modele_simule)
    if outils:
        modele = modele.bind_tools(outils)
    prompt = agent.data.system_prompt + (CONSIGNES_OUTILS if outils else "")

    def appeler_modele(state: MessagesState):
        reponse = modele.invoke([SystemMessage(prompt)] + state["messages"])
        return {"messages": [reponse]}

    def aiguiller(state: MessagesState):
        dernier = state["messages"][-1]
        return "validation" if isinstance(dernier, AIMessage) and dernier.tool_calls else END

    def valider_ecritures(state: MessagesState):
        appels = state["messages"][-1].tool_calls
        sensibles = [a for a in appels if a["name"] in a_valider]
        if not sensibles:
            return {}
        decision = interrupt({
            "type": "validation",
            "actions": [{"id": a["id"], "outil": a["name"], "arguments": a["args"], "bloc": outil_vers_bloc.get(a["name"])}
                        for a in sensibles],
        })
        if isinstance(decision, dict) and decision.get("approuve"):
            return {}
        motif = (decision or {}).get("commentaire") if isinstance(decision, dict) else None
        texte = "Action refusée par l'utilisateur" + (f" : {motif}" if motif else ".")
        # Refus : chaque appel reçoit une réponse, sans rien exécuter.
        return {"messages": [ToolMessage(content=texte, tool_call_id=a["id"], name=a["name"]) for a in appels]}

    def apres_validation(state: MessagesState):
        return "modele" if isinstance(state["messages"][-1], ToolMessage) else "outils"

    graphe = StateGraph(MessagesState)
    graphe.add_node("modele", appeler_modele)
    graphe.add_node("validation", valider_ecritures)
    graphe.add_node("outils", ToolNode(outils, handle_tool_errors=True))
    graphe.add_edge(START, "modele")
    graphe.add_conditional_edges("modele", aiguiller, ["validation", END])
    graphe.add_conditional_edges("validation", apres_validation, ["outils", "modele"])
    graphe.add_edge("outils", "modele")

    sortie = next((n.id for n in wf.noeuds("output")), None)
    return AgentCompile(
        graphe=graphe.compile(checkpointer=checkpointer),
        agent_id=agent.id,
        sortie_id=sortie,
        max_iterations=agent.data.max_iterations,
        memoire=agent.data.memory,
        outil_vers_bloc=outil_vers_bloc,
    )
