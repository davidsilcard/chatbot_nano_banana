import uuid
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from .session_store import SessionStore, InMemorySessionStore


class ConversationState(BaseModel):
    """
    Armazena o estado completo de uma sessão de conversa.
    """

    session_id: str
    chat_history: List[Dict[str, str]] = Field(default_factory=list)
    retrieved_products: List[Dict[str, Any]] = Field(default_factory=list)
    selected_product: Optional[Dict[str, Any]] = None
    shown_product_ids: List[int] = Field(default_factory=list)
    cliente: Optional[Dict[str, Any]] = None
    recent_purchases: List[Dict[str, Any]] = Field(default_factory=list)
    last_viewed_category: Optional[str] = None


class SessionManager:
    """Gerencia as sessões de conversa delegando a um ``SessionStore``."""

    def __init__(self, store: Optional[SessionStore] = None) -> None:
        self.store: SessionStore = store or InMemorySessionStore()

    def get_or_create_session(self, session_id: Optional[str] = None) -> ConversationState:
        """Recupera uma sessão existente ou cria uma nova se o ID não for fornecido ou não existir."""
        if session_id:
            existing = self.store.get(session_id)
            if existing:
                return existing

        new_session_id = session_id or str(uuid.uuid4())
        new_session = ConversationState(session_id=new_session_id)
        self.store.create(new_session)
        return new_session

    def update_session(self, session_id: str, state: ConversationState) -> None:
        """Atualiza o estado de uma sessão."""
        if session_id != state.session_id:
            raise ValueError("ID da sessão não corresponde ao estado fornecido.")
        if not self.store.get(session_id):
            raise ValueError(f"Sessão com ID '{session_id}' não encontrada.")
        self.store.update(state)

    def get_session(self, session_id: str) -> Optional[ConversationState]:
        """Obtém uma sessão pelo ID."""
        return self.store.get(session_id)


# Instância global do gerenciador de sessão para ser usada em toda a aplicação.
# Isso garante que o estado seja compartilhado entre as requisições.
session_manager = SessionManager()
