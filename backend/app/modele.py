"""Création du modèle de langage décrit par le bloc Agent (+ modèle simulé pour les tests)."""
from __future__ import annotations

from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.schemas import AgentData


class ModeleSimule(BaseChatModel):
    """Modèle sans réseau : renvoie une suite de réponses écrites à l'avance."""

    reponses: list[AIMessage]
    position: int = 0

    @property
    def _llm_type(self) -> str:
        return "simule"

    def bind_tools(self, tools: Any, **kwargs: Any):
        return self

    def _generate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs) -> ChatResult:
        if self.position >= len(self.reponses):
            message = AIMessage(content="Terminé.")
        else:
            message = self.reponses[self.position]
            self.position += 1
        return ChatResult(generations=[ChatGeneration(message=message)])


def creer_modele(data: AgentData, simule: BaseChatModel | None = None) -> BaseChatModel:
    """google_genai (Gemini), groq ou ollama, via init_chat_model de LangChain."""
    if data.provider == "simule":
        if simule is None:
            raise ValueError("Le fournisseur 'simule' nécessite un modèle simulé (tests).")
        return simule
    if not data.model:
        raise ValueError("Le bloc Agent n'a pas de modèle.")
    from langchain.chat_models import init_chat_model

    return init_chat_model(data.model, model_provider=data.provider, temperature=data.temperature)
