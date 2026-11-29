import argparse
import json
from collections import Counter
from pathlib import Path
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:18081/api/version")
    parser.add_argument("--count", type=int, default=200)
    args = parser.parse_args()
    if not 100 <= args.count <= 200:
        parser.error("--count must be between 100 and 200")

    results = Path(__file__).with_name("results.jsonl")
    counts = Counter()
    with results.open("w") as output:
        for number in range(1, args.count + 1):
            request = Request(args.url, headers={"X-Demo-Request-ID": f"split-{number:03d}"})
            with urlopen(request, timeout=10) as response:
                payload = json.load(response)
                version = response.headers.get("X-App-Version")
                if response.status != 200 or version != payload.get("version") or version not in ("v1", "v2"):
                    raise RuntimeError(f"Unexpected response #{number}: {response.status} {version} {payload}")
                counts[version] += 1
                output.write(json.dumps({"request": number, "version": version, "pod": payload["pod"]}) + "\n")

    summary = {
        "requests": args.count,
        "v1": counts["v1"],
        "v2": counts["v2"],
        "v1_percent": round(100 * counts["v1"] / args.count, 1),
        "v2_percent": round(100 * counts["v2"] / args.count, 1),
    }
    Path(__file__).with_name("results.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
