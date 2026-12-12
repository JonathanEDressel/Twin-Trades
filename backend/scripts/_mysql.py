"""Run the MySQL command-line tools (mysqldump, mysql) for the backup scripts.

Two ways, chosen by settings:
* MYSQL_DOCKER_CONTAINER set: run them inside that container (`docker exec`),
  connecting to the server in the container.
* otherwise: the binaries from MYSQL_BIN (or PATH), connecting to DB_HOST:DB_PORT.

The password never goes on a command line (where other users of the machine
could read it from the process list): it is passed in a temporary option file
readable only by us, or to docker as MYSQL_PWD taken from our environment.
"""
import os
import re
import shutil
import stat
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

from app.helper.Config import settings

DB_NAME_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")


def check_db_name(name: str) -> str:
    if not DB_NAME_RE.match(name):
        raise SystemExit(f"Not a safe database name: {name!r} (letters, digits and _ only)")
    return name


def _binary(name: str) -> str:
    if settings.MYSQL_BIN:
        for candidate in (Path(settings.MYSQL_BIN) / name, Path(settings.MYSQL_BIN) / f"{name}.exe"):
            if candidate.exists():
                return str(candidate)
    found = shutil.which(name)
    if not found:
        raise SystemExit(
            f"{name} not found. Install the MySQL client tools, set MYSQL_BIN to their folder, "
            "or set MYSQL_DOCKER_CONTAINER to run them inside the database's container."
        )
    return found


@contextmanager
def command(tool: str, args: list[str], user: str | None = None, password: str | None = None):
    """Yield (argv, env) for running `tool` with `args` against the configured server."""
    user = user or settings.DB_USER
    password = settings.DB_PASSWORD if password is None else password
    env = dict(os.environ)

    if settings.MYSQL_DOCKER_CONTAINER:
        env["MYSQL_PWD"] = password
        yield (["docker", "exec", "-i", "-e", "MYSQL_PWD", settings.MYSQL_DOCKER_CONTAINER,
                tool, "--protocol=TCP", "-h", "127.0.0.1", "-P", "3306", "-u", user, *args], env)
        return

    fd, path = tempfile.mkstemp(prefix="twintrades-my-", suffix=".cnf")
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(f"[client]\nuser={user}\npassword=\"{password}\"\n"
                    f"host={settings.DB_HOST}\nport={settings.DB_PORT}\n")
        # --defaults-extra-file must be the first option.
        yield ([_binary(tool), f"--defaults-extra-file={path}", *args], env)
    finally:
        os.remove(path)


def run_sql(sql: str, database: str | None = None, user: str | None = None,
            password: str | None = None) -> list[list[str]]:
    """Run SQL with the mysql client and return the rows (tab-separated, no headers)."""
    args = ["-N", "-B", "-e", sql] + ([database] if database else [])
    with command("mysql", args, user, password) as (argv, env):
        result = subprocess.run(argv, env=env, capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f"mysql failed: {result.stderr.strip()}")
    return [line.split("\t") for line in result.stdout.splitlines() if line]
