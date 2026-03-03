from src.config.settings import get_settings

# Configuração usada por scripts e pelo pipeline do Scrapy.
# As chaves são compatíveis com psycopg2.connect(**DATABASE_CONFIG)
_s = get_settings()
DATABASE_CONFIG = {
    "dbname": _s.DB_NAME,
    "user": _s.DB_USER,
    "password": _s.DB_PASSWORD,
    "host": _s.DB_HOST,
    "port": _s.DB_PORT,
}
