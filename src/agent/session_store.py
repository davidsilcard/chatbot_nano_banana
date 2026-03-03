from __future__ import annotations

"""Utilities for persisting conversation sessions.

This module defines an abstract :class:`SessionStore` interface used by the
:class:`SessionManager`. Two concrete implementations are provided:

``InMemorySessionStore``
    Stores sessions in a local ``dict``. This is the default backend and is
    useful for tests and development.
``RedisSessionStore``
    Persists sessions in a Redis instance. Each session is serialised as JSON
    using Pydantic's ``model_dump_json``/``model_validate_json`` helpers.
    The adapter is optional and only required when Redis persistence is
    desired; the ``redis`` package must be installed separately.
"""

from abc import ABC, abstractmethod
from typing import Optional, Dict, TYPE_CHECKING

try:  # pragma: no cover - optional dependency
    import redis  # type: ignore
except Exception:  # pragma: no cover - handled at runtime
    redis = None  # type: ignore

if TYPE_CHECKING:  # pragma: no cover
    from .session_manager import ConversationState


class SessionStore(ABC):
    """Interface for session persistence backends."""

    @abstractmethod
    def get(self, session_id: str) -> Optional[ConversationState]:
        """Retrieve a session by its id."""

    @abstractmethod
    def create(self, session: ConversationState) -> ConversationState:
        """Persist a new session."""

    @abstractmethod
    def update(self, session: ConversationState) -> None:
        """Persist an existing session."""


class InMemorySessionStore(SessionStore):
    """Simple in-memory ``SessionStore`` implementation."""

    def __init__(self) -> None:
        self._sessions: Dict[str, ConversationState] = {}

    def get(self, session_id: str) -> Optional[ConversationState]:
        return self._sessions.get(session_id)

    def create(self, session: ConversationState) -> ConversationState:
        self._sessions[session.session_id] = session
        return session

    def update(self, session: ConversationState) -> None:
        if session.session_id not in self._sessions:
            raise KeyError(f"Sessão com ID '{session.session_id}' não encontrada.")
        self._sessions[session.session_id] = session


class RedisSessionStore(SessionStore):
    """Redis-backed ``SessionStore`` implementation."""

    def __init__(self, client: "redis.Redis", prefix: str = "session:") -> None:
        if redis is None:  # pragma: no cover - runtime check
            raise RuntimeError("redis package is required to use RedisSessionStore")
        self.client = client
        self.prefix = prefix

    def _key(self, session_id: str) -> str:
        return f"{self.prefix}{session_id}"

    def get(self, session_id: str) -> Optional[ConversationState]:
        data = self.client.get(self._key(session_id))
        if data is None:
            return None
        if isinstance(data, bytes):
            data = data.decode("utf-8")
        from .session_manager import ConversationState  # local import to avoid circular dependency
        return ConversationState.model_validate_json(data)

    def create(self, session: ConversationState) -> ConversationState:
        self.client.set(self._key(session.session_id), session.model_dump_json())
        return session

    def update(self, session: ConversationState) -> None:
        key = self._key(session.session_id)
        if not self.client.exists(key):
            raise KeyError(f"Sessão com ID '{session.session_id}' não encontrada.")
        self.client.set(key, session.model_dump_json())
