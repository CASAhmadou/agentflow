"""Contrat JSON du workflow (format nodes/edges de React Flow), validé par Pydantic."""
from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field


class Base(BaseModel):
    # React Flow ajoute des champs (selected, measured, dragging...) : on les ignore.
    model_config = ConfigDict(extra="ignore")


class Position(Base):
    x: float = 0
    y: float = 0


# ----------------------------------------------------------- données par bloc
class InputData(Base):
    welcome: str = "Bonjour, que puis-je faire pour vous ?"


class AgentData(Base):
    provider: str = "google_genai"  # google_genai | groq | ollama | simule
    model: str = ""
    system_prompt: str = "Tu es un assistant utile."
    temperature: float = Field(0, ge=0, le=2)
    max_iterations: int = Field(10, ge=1, le=50)
    memory: bool = True


class ExcelData(Base):
    root: str = "workspace/data"
    allow_write: bool = True
    human_review: bool = True


class FsData(Base):
    root: str = "workspace"
    extensions: list[str] = [".xlsx", ".csv", ".txt"]
    allow_write: bool = True
    allow_delete: bool = False
    human_review: bool = True


class OutputData(Base):
    format: Literal["texte", "markdown"] = "markdown"


# ----------------------------------------------------------- blocs
class NoeudBase(Base):
    id: str
    position: Position = Position()


class InputNode(NoeudBase):
    type: Literal["input"]
    data: InputData = InputData()


class AgentNode(NoeudBase):
    type: Literal["agent"]
    data: AgentData = AgentData()


class ExcelNode(NoeudBase):
    type: Literal["excel_tool"]
    data: ExcelData = ExcelData()


class FsNode(NoeudBase):
    type: Literal["fs_tool"]
    data: FsData = FsData()


class OutputNode(NoeudBase):
    type: Literal["output"]
    data: OutputData = OutputData()


Noeud = Annotated[
    Union[InputNode, AgentNode, ExcelNode, FsNode, OutputNode],
    Field(discriminator="type"),
]

TYPES_OUTILS = {"excel_tool", "fs_tool"}


class Edge(Base):
    id: str | None = None
    source: str
    target: str
    sourceHandle: str | None = None
    targetHandle: str | None = None


class Workflow(Base):
    id: str
    name: str = "Sans titre"
    nodes: list[Noeud] = []
    edges: list[Edge] = []

    # Aides utilisées par le compilateur
    def noeuds(self, type_: str) -> list:
        return [n for n in self.nodes if n.type == type_]

    def noeud(self, id_: str):
        return next((n for n in self.nodes if n.id == id_), None)

    def noeud_unique(self, type_: str):
        trouves = self.noeuds(type_)
        if len(trouves) != 1:
            raise ValueError(f"Il faut exactement un bloc '{type_}' (trouvé : {len(trouves)})")
        return trouves[0]

    def relies_a(self, cible_id: str, poignee: str | None = None) -> list:
        """Blocs dont une arête arrive sur cible_id (sur la poignée donnée)."""
        ids = [
            e.source
            for e in self.edges
            if e.target == cible_id and (poignee is None or e.targetHandle == poignee)
        ]
        return [n for n in self.nodes if n.id in ids]


class ErreurValidation(BaseModel):
    node_id: str | None
    message: str
