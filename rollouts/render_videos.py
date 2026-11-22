import json
import re
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parent
LOGS = ROOT / "logs"
VIDEOS = ROOT / "videos"
FONT = next(
    path for path in (
        "/System/Library/Fonts/Menlo.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationMono-Regular.ttf",
    ) if Path(path).exists()
)
TITLE_FONT = ImageFont.truetype(FONT, 27)
TEXT_FONT = ImageFont.truetype(FONT, 17)
SMALL_FONT = ImageFont.truetype(FONT, 15)
WIDTH, HEIGHT = 1280, 720

TITLES = {
    "rolling": ("Rolling Update", "Deployment: две реплики, maxSurge=1, maxUnavailable=0"),
    "bluegreen": ("Blue / Green", "HTTPRoute: v1 → v2 → v1 (откат)"),
    "canary": ("Canary", "HTTPRoute: 90/10 → 50/50 → 0/100"),
    "ab": ("A/B", "X-Audience: beta → v2; остальные → v1"),
    "shadow": ("Shadow", "RequestMirror: клиент → v1, копия → read-only v2"),
}


def source_lines(name):
    lines = (LOGS / f"{name}.log").read_text().splitlines()
    if name == "rolling":
        selected = [line for line in lines if re.search(r"Strategy:|\$ kubectl|rolling-before|rolling: requests=|rolling-after|rolling-restored|deployment.apps|successfully rolled out|Demo finished", line)]
    elif name == "canary":
        selected = [line for line in lines if not re.search(r": (20|60|120|140|160|180)/200", line)]
    elif name == "shadow":
        selected = [line for line in lines if line.startswith("[") and re.search(r"Strategy:|\$ kubectl apply|HTTPRoute|shadow-client:|POST /api/tasks:|DELETE /api/tasks/|No duplicate|mirrored requests|Demo finished", line)]
        backend = [json.loads(line) for line in (LOGS / "shadow-backend.log").read_text().splitlines() if line.startswith("{")]
        for item in backend:
            if item["request_id"] in {"shadow-client-0000", "shadow-client-0019", "shadow-write-0001", "shadow-write-0002"}:
                selected.append(f"shadow pod: {item['method']} {item['path']} → {item['status']} (request_id={item['request_id']})")
    else:
        selected = lines
    return [line.replace(str(ROOT.parent) + "/", "")[:130] for line in selected]


def frame(name, lines, number, path):
    image = Image.new("RGB", (WIDTH, HEIGHT), "#10151d")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((28, 25, WIDTH - 28, HEIGHT - 25), radius=18, fill="#19222e")
    draw.ellipse((51, 47, 66, 62), fill="#f07178")
    draw.ellipse((75, 47, 90, 62), fill="#e3b341")
    draw.ellipse((99, 47, 114, 62), fill="#7bc96f")
    title, description = TITLES[name]
    draw.text((145, 43), title, font=TITLE_FONT, fill="#f4f6f8")
    draw.text((54, 95), description, font=SMALL_FONT, fill="#a8c6df")
    draw.line((54, 128, WIDTH - 54, 128), fill="#405166", width=2)
    visible = lines[max(0, number - 24):number]
    for index, line in enumerate(visible):
        color = "#d5e2f0"
        if "$ kubectl" in line:
            color = "#8fd6a3"
        elif "v2" in line or "green" in line or "beta" in line:
            color = "#e9c67a"
        if "error" in line.lower():
            color = "#ff7777"
        draw.text((54, 151 + index * 21), line, font=TEXT_FONT, fill=color)
    draw.line((54, 670, WIDTH - 54, 670), fill="#405166", width=2)
    draw.text((54, 681), f"Данные: rollouts/logs/{name}.log  ·  minikube / Envoy Gateway", font=SMALL_FONT, fill="#8294a9")
    image.save(path)


def render(name):
    lines = source_lines(name)
    if not lines:
        raise RuntimeError(f"No log lines for {name}")
    VIDEOS.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f"{name}-video-") as directory:
        directory = Path(directory)
        sequence = directory / "frames.txt"
        entries = []
        indexes = list(range(0, len(lines) + 1, 2))
        if indexes[-1] != len(lines):
            indexes.append(len(lines))
        for step, index in enumerate(indexes):
            path = directory / f"frame-{step:03d}.png"
            frame(name, lines, index, path)
            entries.append(f"file '{path}'\nduration {2.0 if index == 0 else 0.9}\n")
        entries.append(f"file '{path}'\nduration 4.0\n")
        sequence.write_text("".join(entries))
        subprocess.run([
            "ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(sequence),
            "-vf", "fps=15,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "25",
            "-movflags", "+faststart", str(VIDEOS / f"{name}.mp4"),
        ], check=True)
        frame(name, lines, len(lines), VIDEOS / f"{name}.png")
    print(f"{name}: {len(lines)} log lines -> {VIDEOS / (name + '.mp4')}")


for strategy in TITLES:
    render(strategy)
