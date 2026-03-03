import os
import psycopg
from psycopg_pool import ConnectionPool
from src.utils.logger import get_logger
from src.config.settings import get_settings
logger = get_logger(__name__)

# Mantém um cache de pools indexado por credenciais para suportar diferentes usuários
_pools = {}


def get_connection_pool(user=None, password=None, is_superuser=False):
    """Retorna um pool de conexões reutilizável."""
    settings = get_settings()
    conn_user = user or settings.DB_USER
    conn_password = password or settings.DB_PASSWORD
    pool_key = (conn_user, conn_password)

    if pool_key not in _pools:
        sslmode = (settings.DB_SSLMODE or "").strip()
        conninfo = (
            f"dbname={settings.DB_NAME} "
            f"user={conn_user} "
            f"password={conn_password} "
            f"host={settings.DB_HOST} "
            f"port={settings.DB_PORT}"
        )
        if sslmode:
            conninfo += f" sslmode={sslmode}"
        pool = ConnectionPool(
            conninfo=conninfo,
            min_size=1,
            max_size=int(settings.DB_POOL_MAX_SIZE),
        )
        if is_superuser:
            # Garante que a extensão vetorial exista
            with pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
                    logger.info(
                        "Extensão 'vector' garantida na conexão do pool pelo superusuário."
                    )
        _pools[pool_key] = pool

    return _pools[pool_key]


class _PooledConnectionWrapper:
    """
    Wrapper para conexões retiradas via pool.getconn(), garantindo que
    `close()` e o contexto `with` devolvam a conexão ao pool via `putconn()`.
    """

    def __init__(self, pool: ConnectionPool, conn: psycopg.Connection) -> None:
        self._pool = pool
        self._conn = conn

    # Encaminha atributos para a conexão real (cursor, transaction, etc.)
    def __getattr__(self, name):  # pragma: no cover - proxy simples
        return getattr(self._conn, name)

    def close(self) -> None:
        try:
            self._pool.putconn(self._conn)
        except Exception:
            try:
                self._conn.close()
            except Exception:
                pass

    # Suporte a with-statement
    def __enter__(self):
        return self._conn

    def __exit__(self, exc_type, exc, tb):
        self.close()


def get_db_connection(user=None, password=None, is_superuser=False):
    """Obtém uma conexão do pool correspondente e devolve um wrapper seguro."""
    pool = get_connection_pool(user=user, password=password, is_superuser=is_superuser)
    try:
        conn = pool.getconn()
        if conn.closed:
            logger.warning("Conexão obtida do pool está fechada; obtendo nova.")
            pool.putconn(conn)
            conn = pool.getconn()
        conn.autocommit = True
        return _PooledConnectionWrapper(pool, conn)
    except psycopg.OperationalError:
        logger.error("Erro ao obter conexão do pool.", exc_info=True)
        raise


def close_pools():
    """Encerra todos os pools de conexões abertos."""
    for pool in _pools.values():
        pool.close()
    _pools.clear()
