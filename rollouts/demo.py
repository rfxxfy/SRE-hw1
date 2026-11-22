import argparse
import json
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "rollouts" / "logs"
GATEWAY = "http://127.0.0.1:18080"


def show(message):
    print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)


def kubectl(*args, check=True):
    show("$ kubectl " + " ".join(args))
    result = subprocess.run(["kubectl", *args], text=True, capture_output=True, check=False)
    if result.stdout.strip():
        print(result.stdout.strip(), flush=True)
    if result.stderr.strip():
        print(result.stderr.strip(), file=sys.stderr, flush=True)
    if check and result.returncode:
        raise RuntimeError(f"kubectl exited with {result.returncode}")
    return result.stdout


def route(name):
    kubectl("apply", "-f", str(ROOT / "rollouts" / "routes" / f"{name}.yaml"))
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        result = subprocess.run(["kubectl", "get", "httproute", "taskboard-route", "-o", "json"], text=True, capture_output=True)
        if result.returncode == 0:
            data = json.loads(result.stdout)
            generation = data["metadata"]["generation"]
            conditions = data.get("status", {}).get("parents", [{}])[0].get("conditions", [])
            if all(any(c.get("type") == key and c.get("status") == "True" and c.get("observedGeneration") == generation for c in conditions) for key in ("Accepted", "ResolvedRefs")):
                show(f"HTTPRoute {name}: Accepted=True, ResolvedRefs=True, generation={generation}")
                time.sleep(1)
                return
        time.sleep(0.5)
    raise RuntimeError(f"HTTPRoute {name} was not accepted")


def request(path="/api/version", method="GET", body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    request = Request(GATEWAY + path, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})
    with urlopen(request, timeout=10) as response:
        payload = response.read()
        return response.status, response.headers.get("X-App-Version"), json.loads(payload) if payload else None


def sample(label, count, headers=None):
    versions = Counter()
    with (LOGS / f"{label}.jsonl").open("w") as output:
        for index in range(count):
            request_id = f"{label}-{index:04d}"
            status, version, data = request(headers={"X-Demo-Request-ID": request_id, **(headers or {})})
            if status != 200 or version != data["version"]:
                raise RuntimeError(f"bad response: {status} {version} {data}")
            versions[version] += 1
            output.write(json.dumps({"request_id": request_id, "version": version, "pod": data["pod"], "audience": (headers or {}).get("X-Audience", "")}) + "\n")
            if (index + 1) % 20 == 0 or index + 1 == count:
                show(f"{label}: {index + 1}/{count}, versions={dict(versions)}")
    return versions


def expect(label, count, version, headers=None):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            if request(headers=headers)[1] == version:
                break
        except Exception:
            pass
        time.sleep(0.5)
    else:
        raise RuntimeError(f"{label}: version {version} did not become available")
    versions = sample(label, count, headers)
    if versions != {version: count}:
        raise RuntimeError(f"{label}: expected only {version}, got {versions}")


def rolling():
    route("blue")
    kubectl("set", "image", "deployment/taskboard-web", "web=taskboard:release-v1")
    kubectl("rollout", "status", "deployment/taskboard-web", "--timeout=180s")
    expect("rolling-before", 20, "v1")
    show("RollingUpdate: maxSurge=1, maxUnavailable=0")
    kubectl("set", "image", "deployment/taskboard-web", "web=taskboard:release-v2")
    rollout = subprocess.Popen(["kubectl", "rollout", "status", "deployment/taskboard-web", "--timeout=180s"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    versions = Counter()
    with (LOGS / "rolling-during.jsonl").open("w") as output:
        index = 0
        while rollout.poll() is None or index < 40:
            request_id = f"rolling-during-{index:04d}"
            try:
                status, version, data = request(headers={"X-Demo-Request-ID": request_id})
                versions[version] += 1
                output.write(json.dumps({"request_id": request_id, "version": version, "pod": data["pod"], "status": status}) + "\n")
            except Exception as exc:
                output.write(json.dumps({"request_id": request_id, "error": str(exc)}) + "\n")
            if index % 10 == 0:
                show(f"rolling: requests={index + 1}, versions={dict(versions)}")
                kubectl("get", "pods", "-l", "app=taskboard-web", "-o", "wide")
            index += 1
            if index > 300:
                break
            time.sleep(0.15)
    show(rollout.communicate()[0].strip())
    expect("rolling-after", 20, "v2")
    kubectl("set", "image", "deployment/taskboard-web", "web=taskboard:release-v1")
    kubectl("rollout", "status", "deployment/taskboard-web", "--timeout=180s")
    expect("rolling-restored", 10, "v1")


def bluegreen():
    route("blue")
    expect("bluegreen-blue", 20, "v1")
    route("green")
    expect("bluegreen-green", 20, "v2")
    route("blue")
    expect("bluegreen-rollback", 20, "v1")


def canary():
    for name, label, count in (("canary-90-10", "canary-90-10", 200), ("canary-50-50", "canary-50-50", 200), ("canary-0-100", "canary-0-100", 60)):
        route(name)
        versions = sample(label, count)
        if name == "canary-90-10" and not (5 <= versions["v2"] <= 40):
            raise RuntimeError(f"90/10 split not observed: {versions}")
        if name == "canary-50-50" and not (70 <= versions["v2"] <= 130):
            raise RuntimeError(f"50/50 split not observed: {versions}")
        if name == "canary-0-100" and versions != {"v2": count}:
            raise RuntimeError(f"0/100 split not observed: {versions}")
    route("blue")


def ab():
    route("ab")
    expect("ab-default", 30, "v1")
    expect("ab-beta", 30, "v2", {"X-Audience": "beta"})
    route("blue")


def shadow():
    route("shadow")
    expect("shadow-client", 20, "v1")
    request_id = "shadow-write-0001"
    title = "Temporary shadow verification task"
    status, version, data = request("/api/tasks", "POST", {"title": title}, {"X-Demo-Request-ID": request_id})
    show(f"POST /api/tasks: status={status}, version={version}, id={data['id']}")
    if status != 201 or version != "v1":
        raise RuntimeError("shadow primary write failed")
    status, version, _ = request(f"/api/tasks/{data['id']}", "DELETE", headers={"X-Demo-Request-ID": "shadow-write-0002"})
    show(f"DELETE /api/tasks/{data['id']}: status={status}, version={version}")
    if status != 204 or version != "v1":
        raise RuntimeError("shadow primary cleanup failed")
    _, _, tasks = request("/api/tasks")
    if any(task["title"] == title for task in tasks):
        raise RuntimeError("shadow duplicated a write")
    show("No duplicate task remained in PostgreSQL")
    time.sleep(3)
    logs = kubectl("logs", "deployment/taskboard-shadow", "--since=5m")
    matching = [line for line in logs.splitlines() if "shadow-client-" in line or "shadow-write-" in line]
    (LOGS / "shadow-backend.log").write_text("\n".join(matching) + "\n")
    show(f"shadow backend received {len(matching)} mirrored requests; client saw only v1")
    if len(matching) < 22 or not any('"status": 204' in line for line in matching):
        raise RuntimeError("shadow mirror or write protection was not observed")
    route("blue")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("strategy", choices=("rolling", "bluegreen", "canary", "ab", "shadow"))
    args = parser.parse_args()
    LOGS.mkdir(exist_ok=True)
    show(f"Strategy: {args.strategy}")
    try:
        {"rolling": rolling, "bluegreen": bluegreen, "canary": canary, "ab": ab, "shadow": shadow}[args.strategy]()
    finally:
        show("Demo finished")


if __name__ == "__main__":
    main()
