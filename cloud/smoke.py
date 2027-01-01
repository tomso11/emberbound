"""Exercise the protected Worker and real local D1 with disposable data."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
import json
import os
from pathlib import Path
import signal
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener

from stage import stage


ISSUER = "https://smoke-test.cloudflareaccess.com"
EMAIL = "owner@example.test"

CREATE_ASSERTION = """
const {generateKeyPairSync, sign} = require('node:crypto');
const [iss, email] = process.argv.slice(1);
const {publicKey, privateKey} = generateKeyPairSync('rsa', {modulusLength: 2048});
const encode = value => Buffer.from(JSON.stringify(value)).toString('base64url');
const header = encode({alg: 'RS256', kid: 'smoke'});
const claims = encode({iss, email, aud: ['smoke'], type: 'app', exp: Math.floor(Date.now() / 1000) + 600});
const signed = header + '.' + claims;
const signature = sign('sha256', Buffer.from(signed), privateKey).toString('base64url');
console.log(JSON.stringify({key: publicKey.export({format: 'jwk'}), token: signed + '.' + signature}));
"""


def prepare_probe(directory, origin):
    stage(directory)
    assertion = json.loads(subprocess.check_output(["node", "-e", CREATE_ASSERTION, ISSUER, EMAIL]))
    config = directory / "wrangler.toml"
    text = config.read_text()
    for name, value in {"APP_ORIGIN": origin, "ACCESS_ISSUER": ISSUER, "ACCESS_AUDIENCE": "smoke",
                        "ACCESS_EMAIL": EMAIL}.items():
        text = text.replace(f'{name} = ""', f"{name} = {json.dumps(value)}")
    config.write_text(text)
    # Inject the synthetic public key only into the disposable loopback Worker.
    with (directory / "src" / "worker.py").open("a") as worker:
        worker.write(f"""
from emberbound import cloud_api

async def smoke_keys(issuer):
    return {{"smoke": {assertion['key']!r}}}

cloud_api._keys = smoke_keys
""")
    return assertion["token"]


def request(origin, path, token=None, payload=None, post_origin=None):
    headers = {"Cf-Access-Jwt-Assertion": token} if token else {}
    body = None
    if payload is not None:
        headers.update({"Content-Type": "application/json", "Origin": post_origin or origin})
        body = json.dumps(payload).encode()
    # Wrangler generates a self-signed certificate for this disposable loopback origin.
    opener = build_opener(ProxyHandler({}), HTTPSHandler(context=ssl._create_unverified_context()))
    try:
        response = opener.open(Request(origin + path, data=body, headers=headers), timeout=10)
    except HTTPError as error:
        response = error
    with response:
        data = response.read()
        if "application/json" in response.headers.get("Content-Type", ""):
            data = json.loads(data)
        return response.status, data, response.headers


def check(origin, token, backup):
    def expect(status, path, credential=token, payload=None, post_origin=None):
        actual, data, headers = request(origin, path, credential, payload, post_origin)
        if actual != status:
            raise RuntimeError(f"{path} returned HTTP {actual}, expected {status}.")
        return data, headers

    for path in ("/", "/api/state", "/api/export"):
        expect(403, path, credential=None)
    expect(403, "/api/restore", credential=None, payload={})
    expect(403, "/api/state", credential=token[:-6] + "AAAAAA")
    asset, headers = expect(200, "/")
    assert b"<title>Emberbound</title>" in asset and headers["Cache-Control"] == "no-store"

    initial, _ = expect(200, "/api/state")
    assert initial["hosted"] and initial["state"]["settings"]["timezone"] == "America/New_York"
    expect(403, "/api/command", payload={}, post_origin="https://forged.example.test")
    classified, _ = expect(200, "/api/classify", payload={"provider": "local",
                                                        "text": "Read a chapter\n\nSort the storage room"})
    assert len(classified["rows"]) == 2

    restored, _ = expect(200, "/api/restore", payload={"expected_revision": initial["revision"],
                                                     "backup_json": json.dumps(backup)})
    exported, _ = expect(200, "/api/export")
    assert restored["result"]["status"] == "restored" and exported["snapshot"] == backup["snapshot"]

    def attempt(text):
        return request(origin, "/api/command", token, {
            "type": "record_activities", "command_id": text, "expected_revision": restored["revision"],
            "rows": [{"template_id": "reading", "tier": "small", "text": text}],
        })

    names = ("Synthetic request A", "Synthetic request B")
    with ThreadPoolExecutor(2) as executor:
        statuses = [entry[0] for entry in executor.map(attempt, names)]
    assert sorted(statuses) == [200, 409], statuses
    retry_status, replay, _ = attempt(names[statuses.index(200)])
    assert retry_status == 200 and replay["state"]["training_xp"] == 20
    final, _ = expect(200, "/api/state")
    assert len(final["state"]["activities"]) == 2 and final["revision"] == restored["revision"] + 1


def wait_for_server(process, origin):
    deadline = monotonic() + 120
    while monotonic() < deadline and process.poll() is None:
        try:
            if request(origin, "/api/state")[0] == 403:
                return
        except (OSError, URLError):
            pass
        sleep(0.5)
    raise RuntimeError("The disposable HTTPS Worker did not start.")


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from emberbound.storage import Storage

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18842, help="An unused IPv4 loopback port.")
    port = parser.parse_args().port
    origin = f"https://127.0.0.1:{port}"
    with TemporaryDirectory(prefix="emberbound-cloud-") as temp:
        root = Path(temp)
        store = Storage(root / "native")
        store.command({"type": "record_activities", "command_id": "smoke-source", "rows": [
            {"template_id": "reading", "tier": "small", "text": "Synthetic reading export"},
        ]})
        directory = root / "worker"
        token = prepare_probe(directory, origin)
        env = {**os.environ, "WRANGLER_LOG_PATH": str(root / "wrangler.log"), "WRANGLER_SEND_METRICS": "false"}
        subprocess.run(["npm", "install", "--no-audit", "--no-fund"], cwd=directory, env=env, check=True)
        subprocess.run(["uv", "run", "pywrangler", "sync"], cwd=directory, env=env, check=True)
        wrangler = ["node", "node_modules/wrangler/bin/wrangler.js"]
        subprocess.run([*wrangler, "d1", "migrations", "apply", "DB", "--local"],
                       cwd=directory, env=env, check=True)
        command = [*wrangler, "dev", "--local", "--local-protocol", "https",
                   "--ip", "127.0.0.1", "--port", str(port)]
        process = subprocess.Popen(command, cwd=directory, env=env, start_new_session=True)
        try:
            wait_for_server(process, origin)
            check(origin, token, store.export())
        finally:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=15)
    print("Verified Worker authentication, asset and JSON transport, backup round-trip, and concurrent D1 saves.")


if __name__ == "__main__":
    main()
