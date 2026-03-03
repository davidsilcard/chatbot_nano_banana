# Wrapper de compatibilidade que expõe get_db_connection() esperado pelos scripts antigos.
# Internamente reutiliza a implementação atual em src.rag.db_manager.
from src.rag.db_manager import get_db_connection

__all__ = ["get_db_connection"]
