import pymysql
from pymysql.cursors import DictCursor
from contextlib import contextmanager
from config import Config


def parse_db_url(url):
    """mysql://user:pass@host:port/db -> kwargs"""
    from urllib.parse import urlparse, unquote
    p = urlparse(url)
    return {
        "host": p.hostname or "localhost",
        "port": p.port or 3306,
        "user": unquote(p.username) if p.username else "root",
        "password": unquote(p.password) if p.password else "",
        "database": p.path.lstrip("/") if p.path else "complexos",
        "charset": "utf8mb4",
        "cursorclass": DictCursor,
        "autocommit": False,
    }


@contextmanager
def get_conn():
    kwargs = parse_db_url(Config.DATABASE_URL)
    conn = pymysql.connect(**kwargs)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def get_cursor(commit=False):
    with get_conn() as conn:
        cur = conn.cursor()
        try:
            yield cur
            if commit:
                conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cur.close()


def query_one(sql, params=None):
    with get_cursor() as cur:
        cur.execute(sql, params or ())
        return cur.fetchone()


def query_all(sql, params=None):
    with get_cursor() as cur:
        cur.execute(sql, params or ())
        return cur.fetchall()


def execute(sql, params=None, commit=True):
    with get_cursor(commit=commit) as cur:
        cur.execute(sql, params or ())
        return cur.lastrowid, cur.rowcount


def executemany(sql, params_list, commit=True):
    with get_cursor(commit=commit) as cur:
        cur.executemany(sql, params_list)
        return cur.rowcount


def init_db(schema_path="schema.sql"):
    """Execute the full schema SQL."""
    with open(schema_path, "r", encoding="utf-8") as f:
        schema = f.read()
    # Split on semicolons, ignore comments/empties
    statements = [s.strip() for s in schema.split(";") if s.strip() and not s.strip().startswith("--")]
    with get_cursor(commit=True) as cur:
        for stmt in statements:
            cur.execute(stmt)
