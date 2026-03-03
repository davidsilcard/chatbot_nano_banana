#!/usr/bin/env python3
import sys
import os
import subprocess
from dotenv import load_dotenv

# Adiciona o diretório raiz do projeto ao sys.path para garantir que o pacote 'src'
# seja importável quando o script for executado diretamente (ex: `python scripts/...`).
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

from src.utils.logger import get_logger
from scripts import (
    initialize_database,
    clear_database_tables,
    run_data_cleaner,
    run_image_moderation,
    populate_related_products,
    run_embedding_generator,
    build_blog_product_relations,
    setup_faqs_schema,
    import_faqs_from_json,
)

from src.rag.db_manager import close_pools

# Carrega as variáveis de ambiente do arquivo .env na raiz do projeto
load_dotenv(os.path.join(project_root, ".env"))

logger = get_logger(__name__)


def run_script(script_module):
    """
    Executa a função main() de um módulo de script importado.
    """
    script_name = script_module.__name__.split(".")[-1] + ".py"
    logger.info("\n" + "=" * 50)
    logger.info("EXECUTANDO: %s", script_name)
    logger.info("=" * 50)

    # Chama a função main() diretamente
    script_module.main()

    logger.info("\n✅ SUCESSO: %s concluído.", script_name)


def run_scrapy_spiders():
    """
    Executa todos os spiders do Scrapy em sequência.
    Ajustes:
      - Define XDG_CACHE_HOME para um diretório gravável (/tmp/.cache) para evitar erros do tldextract.
      - Remove variáveis REQUESTS_CA_BUNDLE / SSL_CERT_FILE do env se apontarem para caminhos inválidos,
        evitando erros de TLS ao usar a biblioteca requests dentro do container.
    """
    logger.info("\n" + "=" * 50)
    logger.info("EXECUTANDO: Scrapers (Scrapy)")
    logger.info("=" * 50)

    # O caminho do projeto Scrapy
    scrapy_project_path = os.path.join(project_root, "src", "trama_vision", "scraping", "zanotti_scraper")

    env = os.environ.copy()
    # project_root é string; use os.path.join para evitar erro de Path '/'
    py_src = os.path.join(project_root, "src")
    env["PYTHONPATH"] = py_src + os.pathsep + project_root + os.pathsep + env.get("PYTHONPATH", "")

    # Garantir cache gravável para tldextract
    cache_dir = "/tmp/.cache"
    try:
        os.makedirs(cache_dir, exist_ok=True)
        env["XDG_CACHE_HOME"] = cache_dir
        logger.info("run_pipeline: definido XDG_CACHE_HOME=%s", cache_dir)
    except Exception as e:
        logger.warning("run_pipeline: falha ao criar cache_dir %s: %s", cache_dir, e)

    # Verificar variáveis de CA que podem apontar para path inválido no container
    for var in ("REQUESTS_CA_BUNDLE", "SSL_CERT_FILE"):
        val = env.get(var)
        if val:
            if not os.path.exists(val):
                logger.warning(
                    "run_pipeline: variável de ambiente %s aponta para caminho inexistente '%s'. Removendo-a do env para evitar erros TLS.",
                    var,
                    val,
                )
                env.pop(var, None)
            else:
                logger.info("run_pipeline: %s is set and exists: %s", var, val)

    # Executa os spiders em sequência, um após o outro.
    subprocess.run(
        ["scrapy", "crawl", "blog_api"],
        cwd=scrapy_project_path,
        check=True,
        env=env,
    )
    subprocess.run(
        ["scrapy", "crawl", "products"],
        cwd=scrapy_project_path,
        check=True,
        env=env,
    )

    logger.info("\n✅ SUCESSO: Scrapers concluídos.")


def main():
    """
    Orquestra a execução de todo o pipeline de dados, desde a criação do banco
    até a geração dos embeddings.
    """
    errors = []
    try:
        # 1. Preparação do Banco de Dados
        run_script(initialize_database)
        run_script(clear_database_tables)

        # 2. Execução dos Scrapers
        try:
            run_scrapy_spiders()
        except (subprocess.CalledProcessError, FileNotFoundError) as e:
            logger.error("\n❌ ERRO durante o scraping: %s", e)
            errors.append(str(e))

        # 2.5. Limpeza dos HTMLs extraídos
        try:
            run_script(run_data_cleaner)
        except (subprocess.CalledProcessError, FileNotFoundError) as e:
            logger.error("\n❌ ERRO durante a limpeza de dados: %s", e)
            errors.append(str(e))

        # 2.6. Popular produtos relacionados
        try:
            run_script(populate_related_products)
        except (subprocess.CalledProcessError, FileNotFoundError) as e:
            logger.error("\n❌ ERRO durante a população de produtos relacionados: %s", e)
            errors.append(str(e))

        # 2.8. Higienização de imagens (remoção de fotos com pessoas)
        if os.getenv("RUN_IMAGE_MODERATION", "true").lower() in ("1", "true", "yes", "on"):
            try:
                run_script(run_image_moderation)
            except (subprocess.CalledProcessError, FileNotFoundError) as e:
                logger.error("\n❌ ERRO durante a moderação de imagens: %s", e)
                errors.append(str(e))

        # 2.9. (Opcional) Importar FAQs do JSON (fonte canônica)
        try:
            import_json_flag = os.getenv("IMPORT_FAQS_JSON", "true").lower() in ("1", "true", "yes", "on")
            faqs_default_path = os.path.join(project_root, "zanotti_faq_rag.json")
            faqs_json_path = os.getenv("FAQS_JSON_PATH", faqs_default_path)
            if import_json_flag:
                if os.path.exists(faqs_json_path):
                    # Garante a tabela antes do import
                    run_script(setup_faqs_schema)
                    # O importador lerá FAQS_JSON_PATH do ambiente (ou usará o padrão)
                    run_script(import_faqs_from_json)
                else:
                    logger.info(
                        "IMPORT_FAQS_JSON habilitado, mas arquivo não encontrado em %s. Pulando import.", faqs_json_path
                    )
        except (subprocess.CalledProcessError, FileNotFoundError) as e:
            logger.error("\n❌ ERRO durante importação de FAQs JSON: %s", e)
            errors.append(str(e))

        # 3. Geração dos Embeddings
        run_script(run_embedding_generator)

        # 4. (Opcional) Pré-computar relações Blog → Produtos
        # Ativado por padrão. Para desativar, defina BUILD_BLOG_PRODUCT_RELATIONS=false no ambiente.
        if os.getenv("BUILD_BLOG_PRODUCT_RELATIONS", "true").lower() in ("1", "true", "yes", "on"):
            try:
                run_script(build_blog_product_relations)
            except (subprocess.CalledProcessError, FileNotFoundError) as e:
                logger.error("\n❌ ERRO durante a geração de relações blog→produtos: %s", e)
                errors.append(str(e))

        logger.info("\n🎉🎉🎉 PIPELINE COMPLETO! O banco de dados está pronto para uso. 🎉🎉🎉")
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        # Não confiar em atributos específicos do erro (ex: e.cmd nem sempre existe).
        logger.error("\n❌ ERRO: O pipeline foi interrompido: %s", e)
        errors.append(str(e))

    if errors:
        logger.error("\nO pipeline foi concluído, mas encontrou os seguintes erros:")
        for error in errors:
            logger.error("- %s", error)

    close_pools()
    logger.info("Pools de conexão encerrados.")


if __name__ == "__main__":
    main()
