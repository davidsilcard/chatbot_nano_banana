#!/usr/bin/env python3
import logging
import os
import sys
from pathlib import Path
import requests

# Garantir que 'src' seja importável quando rodar como script
project_root = Path(__file__).resolve().parents[2]  # .../scripts/archive -> repo root
sys.path.insert(0, str(project_root))

try:
    from src.utils.logger import get_logger
except Exception:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )

    def get_logger(name):  # type: ignore
        return logging.getLogger(name)

logger = get_logger(__name__)
logger.setLevel(logging.DEBUG)

url = "https://zanotti.com.br/blog/wp-json/wp/v2/posts?per_page=1&_embed=1"
logger.info("URL: %s", url)


def env_proxies():
    http = os.getenv("HTTP_PROXY") or os.getenv("http_proxy")
    https = os.getenv("HTTPS_PROXY") or os.getenv("https_proxy")
    proxies = {}
    if http:
        proxies["http"] = http
    if https:
        proxies["https"] = https
    return proxies or None


def env_verify():
    for var in ("REQUESTS_CA_BUNDLE", "SSL_CERT_FILE"):
        val = os.getenv(var)
        if val:
            if os.path.exists(val):
                return val
            logger.warning("%s definido, mas arquivo não existe: %s", var, val)
    return True  # usa CA padrão do requests/certifi


logger.debug("HTTP_PROXY: %s", os.getenv("HTTP_PROXY") or os.getenv("http_proxy"))
logger.debug("HTTPS_PROXY: %s", os.getenv("HTTPS_PROXY") or os.getenv("https_proxy"))
logger.debug("REQUESTS_CA_BUNDLE: %s", os.getenv("REQUESTS_CA_BUNDLE"))
logger.debug("SSL_CERT_FILE: %s", os.getenv("SSL_CERT_FILE"))
logger.debug("")


def attempt(name, trust_env, proxies, verify):
    logger.info("--- Attempt: %s ---", name)
    sess = requests.Session()
    sess.trust_env = trust_env
    try:
        r = sess.get(url, timeout=30, proxies=proxies, verify=verify)
        logger.info("Status: %s", r.status_code)
        logger.debug("Headers sample: %s", dict(list(r.headers.items())[:5]))
    except Exception as e:
        logger.exception("Exception: %s", e)
    logger.debug("")


proxies = env_proxies()
verify = env_verify()
attempt("trust_env=True, proxies=env, verify=DEFAULT", True, proxies, True)
attempt("trust_env=True, proxies=env, verify=env", True, proxies, verify)
attempt("trust_env=False, proxies=env, verify=env", False, proxies, verify)
attempt("trust_env=False, proxies=None, verify=env", False, None, verify)
