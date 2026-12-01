import os
import secrets
import shutil
import subprocess
from pathlib import Path

from dotenv import dotenv_values, set_key
from psycopg import connect, sql

ROOT = Path(__file__).resolve().parents[1]
BIN = Path(os.environ.get("POSTGRES_BIN", r"C:\Program Files\PostgreSQL\18\bin"))
DIRECTORY = ROOT / "outputs/postgres-local"
CONFIG = ROOT / ".env.postgres.local"
PORT = 55432


def run(*args):
    result = subprocess.run(
        [str(arg) for arg in args],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(
            "Локальный PostgreSQL: команда " + Path(args[0]).name + " не выполнена."
        )


def main():
    if CONFIG.exists():
        config = dotenv_values(CONFIG)
    else:
        if DIRECTORY.exists():
            raise RuntimeError(
                "Каталог сервера существует без конфигурации; автоматическая перезапись запрещена."
            )
        password = secrets.token_urlsafe(36)
        config = {
            "POSTGRES_ADMIN_DSN": f"postgresql://postcode_admin:{password}@127.0.0.1:{PORT}/postgres"
        }
        CONFIG.write_text(
            "\n".join(f"{key}={value}" for key, value in config.items()) + "\n",
            encoding="utf-8",
        )
        password_file = ROOT / "outputs/postgres-init-password.local"
        password_file.parent.mkdir(exist_ok=True)
        password_file.write_text(password, encoding="utf-8")
        try:
            run(
                BIN / "initdb.exe",
                "-D",
                DIRECTORY,
                "-U",
                "postcode_admin",
                "--encoding=UTF8",
                "--locale=C",
                "--auth=scram-sha-256",
                "--pwfile",
                password_file,
            )
        finally:
            password_file.unlink(missing_ok=True)
    status = subprocess.run(
        [str(BIN / "pg_ctl.exe"), "-D", str(DIRECTORY), "status"],
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
        check=False,
    )
    if status.returncode:
        run(
            BIN / "pg_ctl.exe",
            "-D",
            DIRECTORY,
            "-l",
            DIRECTORY / "server.log",
            "-o",
            f"-h 127.0.0.1 -p {PORT} -c log_error_verbosity=terse -c log_min_error_statement=panic",
            "-w",
            "start",
        )
    with connect(config["POSTGRES_ADMIN_DSN"], autocommit=True) as db:
        for name in ("postcode_auth", "postcode_ops"):
            if not db.execute(
                "SELECT 1 FROM pg_database WHERE datname=%s", (name,)
            ).fetchone():
                db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        if not db.execute(
            "SELECT 1 FROM pg_roles WHERE rolname='postcode_app'"
        ).fetchone():
            app_password = secrets.token_urlsafe(36)
            db.execute(
                sql.SQL("CREATE ROLE postcode_app LOGIN PASSWORD {}").format(
                    sql.Literal(app_password)
                )
            )
            config["AUTH_DATABASE_DSN"] = (
                f"postgresql://postcode_app:{app_password}@127.0.0.1:{PORT}/postcode_auth"
            )
            config["OPS_DATABASE_DSN"] = (
                f"postgresql://postcode_app:{app_password}@127.0.0.1:{PORT}/postcode_ops"
            )
            CONFIG.write_text(
                "\n".join(f"{key}={value}" for key, value in config.items()) + "\n",
                encoding="utf-8",
            )
        for name in ("postcode_auth", "postcode_ops"):
            db.execute(
                sql.SQL("ALTER DATABASE {} OWNER TO postcode_app").format(
                    sql.Identifier(name)
                )
            )
    target = ROOT / ".env"
    existing = dotenv_values(target) if target.exists() else {}
    replace_template = all(
        not existing.get(key) or "<" in existing[key]
        for key in ("AUTH_DATABASE_DSN", "OPS_DATABASE_DSN")
    )
    if not target.exists() or replace_template:
        if target.exists():
            backup = ROOT / ".env.before-postgres.local"
            if not backup.exists():
                shutil.copy2(target, backup)
        for key, value in {
            "STORAGE_BACKEND": "postgres",
            "DEMO_MODE": "false",
            "ZONT_MODE": "real",
            "AUTH_DATABASE_DSN": config["AUTH_DATABASE_DSN"],
            "OPS_DATABASE_DSN": config["OPS_DATABASE_DSN"],
        }.items():
            set_key(target, key, value, quote_mode="never")
    print(
        "Локальный PostgreSQL запущен на 127.0.0.1:55432; созданы postcode_auth и postcode_ops."
    )
    print("Секретная конфигурация сохранена только в игнорируемых локальных файлах.")


if __name__ == "__main__":
    main()
