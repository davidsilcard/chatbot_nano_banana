#!/usr/bin/env python3
import os
import psycopg


def create_ia_agent_user():
    """
    Connects to the PostgreSQL database as a superuser and creates a
    read-only user for the AI agent. It expects environment variables
    to be set by the execution environment (e.g., Docker Compose).
    """
    # --- Superuser connection details ---
    db_host = os.getenv("DB_HOST")
    db_port = os.getenv("DB_PORT")
    db_name = os.getenv("DB_NAME")
    db_user = os.getenv("DB_USER")
    db_password = os.getenv("DB_PASSWORD")

    # --- IA Agent user details ---
    ia_user = os.getenv("DB_IA_USER")
    ia_password = os.getenv("DB_IA_PASSWORD")

    if not all([db_host, db_port, db_name, db_user, db_password, ia_user, ia_password]):
        print("Erro: Variáveis de ambiente do banco de dados não estão configuradas.")
        print("Verifique seu arquivo .env.")
        return

    superuser_conn_str = f"host={db_host} port={db_port} dbname={db_name} user={db_user} password={db_password}"

    try:
        with psycopg.connect(superuser_conn_str) as conn:
            with conn.cursor() as cur:
                print(f"Conectado ao banco '{db_name}' como superusuário.")

                # Check if user already exists
                cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (ia_user,))
                if cur.fetchone():
                    print(f"Usuário '{ia_user}' já existe. Atualizando a senha para garantir consistência...")
                    cur.execute(f"ALTER USER {ia_user} WITH PASSWORD '{ia_password}';")
                    print(f"Senha do usuário '{ia_user}' atualizada.")
                else:
                    print(f"Criando usuário '{ia_user}'...")
                    cur.execute(f"CREATE USER {ia_user} WITH PASSWORD '{ia_password}';")

                # Usar 'ALTER DEFAULT PRIVILEGES' é mais robusto para tabelas futuras.
                # No entanto, para simplicidade e compatibilidade, vamos garantir as permissões atuais.
                print(f"Garantindo permissões para o usuário '{ia_user}'...")
                cur.execute(f"GRANT CONNECT ON DATABASE {db_name} TO {ia_user};")  # Permite conectar ao BD
                cur.execute(f"GRANT USAGE ON SCHEMA public TO {ia_user};")  # Permite "ver" o schema public
                cur.execute(
                    f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {ia_user};"
                )  # Permite SELECT nas tabelas atuais
                cur.execute(
                    f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO {ia_user};"
                )  # Permite SELECT em tabelas futuras
                print(f"Permissões de leitura para o usuário '{ia_user}' foram aplicadas com sucesso.")
    except psycopg.Error as e:
        print(f"Erro ao conectar ou configurar o banco de dados: {e}")


if __name__ == "__main__":
    create_ia_agent_user()
