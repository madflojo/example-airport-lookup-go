"""Exercise compiled guests on a private Docker network with no host ports."""

import json
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MYSQL = "mysql@sha256:c11782aa2a96624c1efc121768641d96954faa136d6aa82751b032d8c426ffbc"
REDIS = "redis@sha256:7b6fb55d8b0adcd77269dc52b3cfffe5f59ca5d43dec3c90dbe18aacce7942e1"
TOOLS = "golang@sha256:87a41d2539e5671777734e91f467499ed5eafb1fb1f77221dff2744db7a51775"


def docker(*args, quiet=False):
    return subprocess.check_output(["docker", *args], text=True, timeout=180,
                                   stderr=subprocess.PIPE if quiet else None).strip()


def check(actual, expected):
    if actual != expected:
        raise RuntimeError(f"expected {expected!r}, got {actual!r}")


def fixture(directory):
    # Serve the original fetch URL inside Docker without modifying the guest.
    host = "raw.githubusercontent.com"
    web = directory / "www/davidmegginson/ourairports-data/main"
    web.mkdir(parents=True)
    shutil.copy(ROOT / "tests/fixtures/airports.csv", web)
    subprocess.run([
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
        "-keyout", "key.pem", "-out", "cert.pem", "-days", "1",
        "-subj", f"/CN={host}", "-addext", f"subjectAltName=DNS:{host}",
    ], cwd=directory, check=True, stderr=subprocess.PIPE)
    config = json.loads((ROOT / "config/tarmac-monolith.json").read_text())
    service = config["services"]["airport-lookup"]
    for name in ("fetch", "load"):
        service["functions"][name] = dict(filepath=f"/functions/data/{name}.wasm", pool_size=1)
        service["routes"].append(dict(type="function", function=name))
    service["routes"].append(dict(type="http", path="/load", methods=["POST"], function="load"))
    (directory / "fixture.json").write_text(json.dumps(config))
    return host


def smoke(runtime, directory, mode):
    network = "airport-" + secrets.token_hex(8)
    with ExitStack() as cleanup:
        network_id = docker("network", "create", "--internal", network)
        cleanup.callback(docker, "network", "rm", network_id)

        def start(alias, *args):
            cid = docker("run", "-d", "--network", network, "--network-alias", alias, *args)
            cleanup.callback(docker, "rm", "-fv", cid)
            return cid

        mysql = start("mysql", "--tmpfs", "/var/lib/mysql", "--tmpfs", "/var/run/mysqld",
                      "--tmpfs", "/tmp", "-e", "MYSQL_ROOT_PASSWORD=example",
                      "-e", "MYSQL_DATABASE=example", MYSQL)
        redis = start("redis", "--tmpfs", "/data", REDIS)

        def sql(query, quiet=False):
            return docker("exec", "-e", "MYSQL_PWD=example", mysql, "mysql", "-h127.0.0.1",
                          "-uroot", "-Nse", query, "example", quiet=quiet)

        def kv(*args):
            return docker("exec", redis, "redis-cli", *args)

        for _ in range(60):
            try:
                if sql("SELECT 1", quiet=True) == "1" and kv("ping") == "PONG":
                    break
            except subprocess.CalledProcessError:
                pass
            time.sleep(1)
        else:
            print(docker("logs", mysql), docker("logs", redis))
            raise RuntimeError("MySQL or Redis did not start")

        extra = []
        if mode == "fixture":
            start(fixture(directory), "-v", f"{directory}:/fixture:ro", "-w", "/fixture/www",
                  TOOLS, "openssl", "s_server", "-accept", "443", "-key", "/fixture/key.pem",
                  "-cert", "/fixture/cert.pem", "-WWW", "-quiet")
            extra = ["-v", f"{directory}/cert.pem:/cert:ro", "-e", "SSL_CERT_FILE=/cert",
                     "-v", f"{directory}/fixture.json:/fixture.json:ro"]

        def server(name):
            config = "/fixture.json" if name == "fixture" else f"/config/tarmac-{name}.json"
            cid = start(name, "-v", f"{runtime}:/tarmac:ro", "-v", f"{ROOT}/config:/config:ro",
                        "-v", f"{ROOT}/functions/build:/functions:ro", *extra,
                        "-e", "APP_ENABLE_TLS=false", "-e", "APP_LISTEN_ADDR=0.0.0.0:8080",
                        "-e", f"APP_WASM_FUNCTION_CONFIG={config}", "-e", "APP_ENABLE_SQL=true",
                        "-e", "APP_SQL_TYPE=mysql", "-e", "APP_SQL_DSN=root:example@tcp(mysql:3306)/example",
                        "-e", "APP_ENABLE_KVSTORE=true", "-e", "APP_KVSTORE_TYPE=redis",
                        "-e", "APP_REDIS_SERVER=redis:6379", TOOLS, "/tarmac")
            try:
                docker("exec", cid, "curl", "-fs", "--retry", "8", "--retry-delay", "1",
                       "--retry-connrefused", "--max-time", "5", "localhost:8080/ready")
            except subprocess.CalledProcessError:
                print(docker("logs", cid))
                raise
            return cid

        if mode == "split":
            server("data-manager")
            app = server("lookup")
        else:
            app = server(mode)

        def post(body, path="/"):
            return json.loads(docker("exec", app, "curl", "-fsS", "--max-time", "10",
                                     "-d", body, "localhost:8080" + path))

        check(sql("SELECT COUNT(*) FROM airports"), "20")
        check(kv("exists", "PHX"), "0")
        phx = '{"local_code":"PHX"}'
        first = post(phx)
        check(first["ok"], True)
        check(first["source"], "sql")
        check(first["airport"]["local_code"], "PHX")
        check(first["airport"]["name"], "Phoenix Sky Harbor International Airport")
        check(json.loads(kv("get", "PHX")), first["airport"])
        check(post(phx), dict(first, source="cache"))
        check(post("{"), dict(ok=False, stage="validation", local_code="", error="local_code is required"))
        check(post('{"local_code":"ZZZZ"}'), dict(ok=False, stage="sql_query",
                                                  local_code="ZZZZ", error="airport not found"))
        check(kv("exists", "ZZZZ"), "0")
        if mode == "fixture":
            size = (ROOT / "tests/fixtures/airports.csv").stat().st_size
            check(post("", "/load"), dict(fetched_bytes=size, parsed_airports=1,
                                          successful_upsert=1, failed_upsert=0))
            check(post('{"local_code":"CIX1"}')["airport"]["name"], "CI Fixture Airport")
        print(mode, "passed", flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/sdk_smoke.py /path/to/linux/tarmac")
    binary = Path(sys.argv[1]).resolve(strict=True)
    with tempfile.TemporaryDirectory() as tmp:
        for topology in ("split", "monolith", "fixture"):
            smoke(binary, Path(tmp), topology)
