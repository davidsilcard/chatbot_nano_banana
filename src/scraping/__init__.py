# Pacote de compatibilidade para código legado que importava `src.scraping`.
# Este pacote reexporta os módulos mínimos esperados pelos scripts antigos:
# - storage: fornece get_db_connection()
# - config: fornece DATABASE_CONFIG
#
# Criado para manter compatibilidade sem precisar alterar múltiplos scripts.

from . import storage, config

__all__ = ["storage", "config"]
