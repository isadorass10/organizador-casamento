import os
import ipaddress
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from dotenv import load_dotenv


load_dotenv(Path(__file__).resolve().parent / ".env", override=False)


def producao():
    return os.getenv("FLASK_ENV", "development").strip().lower() == "production"


def loopback(host):
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def conectar_postgres(dsn=None, **parametros):
    try:
        configuracao = conninfo_to_dict(dsn or "", **parametros)
    except psycopg.ProgrammingError:
        raise RuntimeError("Configuração PostgreSQL inválida.") from None
    if configuracao.get("service") or os.getenv("PGSERVICE"):
        raise RuntimeError("Configure a conexão PostgreSQL com host explícito, sem PGSERVICE.")
    host = configuracao.get("host") or os.getenv("PGHOST") or "127.0.0.1"
    hostaddr = configuracao.get("hostaddr") or os.getenv("PGHOSTADDR")
    if any(not h.strip() or "/" in h or chr(92) in h for h in host.split(",")):
        raise RuntimeError("Configure um host TCP explícito para o PostgreSQL.")
    local = (
        not producao() and loopback(host)
        and (not hostaddr or loopback(hostaddr))
    )
    modo = configuracao.get("sslmode") or os.getenv("DB_SSLMODE") or os.getenv("PGSSLMODE")
    if not local and modo not in (None, "verify-full"):
        raise RuntimeError("PostgreSQL fora do loopback local exige sslmode=verify-full.")
    configuracao["host"] = host
    configuracao["sslmode"] = modo or ("disable" if local else "verify-full")
    if not local:
        configuracao["gssencmode"] = "disable"
    raiz = os.getenv("DB_SSLROOTCERT")
    if raiz:
        configuracao.setdefault("sslrootcert", raiz)
    return psycopg.connect(**configuracao, row_factory=dict_row)


class DatabaseConnection:
    def __init__(self):
        database_url = os.getenv("DATABASE_URL")

        # Produção:
        # provedores normalmente disponibilizam uma DATABASE_URL.
        if database_url:
            self.conn = conectar_postgres(database_url)

        # Desenvolvimento local:
        # utiliza as configurações individuais do .env.
        else:
            self.conn = conectar_postgres(
                host=os.getenv("DB_HOST"),
                port=os.getenv("DB_PORT"),
                dbname=os.getenv("DB_NAME"),
                user=os.getenv("DB_USER"),
                password=os.getenv("DB_PASSWORD"),
            )

    def _converter_sql(self, sql):
        """
        Converte os placeholders antigos do SQLite (?)
        para o formato utilizado pelo psycopg (%s).

        Isso mantém compatibilidade com as consultas
        existentes no app.py.
        """
        return sql.replace("?", "%s")

    def execute(self, sql, parametros=None):
        sql = self._converter_sql(sql)

        cursor = self.conn.cursor()

        if parametros is None:
            cursor.execute(sql)
        else:
            cursor.execute(
                sql,
                parametros
            )

        return cursor

    def cursor(self):
        return DatabaseCursor(
            self.conn
        )

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def close(self):
        self.conn.close()


class DatabaseCursor:
    def __init__(self, conn):
        self.cursor_real = conn.cursor()

    def _converter_sql(self, sql):
        return sql.replace("?", "%s")

    def execute(self, sql, parametros=None):
        sql = self._converter_sql(sql)

        if parametros is None:
            self.cursor_real.execute(sql)
        else:
            self.cursor_real.execute(
                sql,
                parametros
            )

        return self

    def fetchone(self):
        return self.cursor_real.fetchone()

    def fetchall(self):
        return self.cursor_real.fetchall()

    @property
    def rowcount(self):
        return self.cursor_real.rowcount

    def close(self):
        self.cursor_real.close()


def get_db_connection():
    return DatabaseConnection()
