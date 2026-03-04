import logging
import sys

from src.config.settings import get_settings


def _resolve_log_level() -> int:
    level_name = str(get_settings().LOG_LEVEL or "INFO").upper().strip()
    level = getattr(logging, level_name, None)
    if isinstance(level, int):
        return level
    return logging.INFO


def get_logger(name: str) -> logging.Logger:
    """
    Configura e retorna um logger com um formato padrao.
    """
    logger = logging.getLogger(name)
    if not logger.handlers:
        log_level = _resolve_log_level()
        logger.setLevel(log_level)

        # Cria um handler que envia logs para o console
        handler = logging.StreamHandler(sys.stdout)
        handler.setLevel(log_level)
        formatter = logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        logger.propagate = False

    return logger
