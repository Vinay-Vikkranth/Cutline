"""Prepare a local demonstration montage from documented public NASA media."""

from pathlib import Path
from urllib.request import Request, urlopen
import hashlib
import subprocess
import concurrent.futures

root = Path(__file__).resolve().parent
cache = root / ".archive"
cache.mkdir(exist_ok=True)
photographs = [
    "Apollo_11_lunar_module.jpg",
    "Earth_Rise_as_Seen_From_Lunar_Surface.jpg",
    "Apollo_11_bootprint_-_GPN-2001-000014.jpg",
]
name = "Pouso_da_Apollo_11_na_Lua.ogg"
slug = hashlib.md5(name.encode()).hexdigest()
sources = {
    "radio.ogg": f"https://upload.wikimedia.org/wikipedia/commons/{slug[0]}/{slug[:2]}/{name}"
}
for code in photographs:
    slug = hashlib.md5(code.encode()).hexdigest()
    sources[code] = (
        f"https://upload.wikimedia.org/wikipedia/commons/{slug[0]}/{slug[:2]}/{code}"
    )


def fetch(item):
    fn, url = item
    if (cache / fn).is_file():
        return
    try:
        with urlopen(
            Request(
                url,
                headers={
                    "User-Agent": "Cutline-Demo/1.0 (local educational portfolio)"
                },
            ),
            timeout=35,
        ) as r:
            data = r.read()
        assert len(data) > 10000
        (cache / fn).write_bytes(data)
        print(fn, len(data))
    except Exception as e:
        print(fn, e)


if __name__ == "__main__":
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        list(pool.map(fetch, sources.items()))
    # Editorial montage. These are archive photos, not synchronized film.
    segments = [
        (0, 0.56, 1.08),
        (1, 0.45, 1.1),
        (0, 0.70, 1.64),
        (1, 0.34, 2.32),
        (0, 0.56, 1.04),
        (1, 0.44, 1.17),
        (0, 0.705, 1.46),
        (2, 0.49, 1.03),
        (1, 0.43, 1.24),
    ]
    for i, (number, cy, z) in enumerate(segments):
        zoom = f"{z}+0.18*on/351" if i % 2 == 0 else f"{z}+0.18-0.18*on/351"
        h = [1236, 1280, 1030][number]
        vf = (
            f"scale=2688:-2,zoompan=z='{zoom}':x='iw*0.438-iw/zoom/2':"
            f"y='ih*{cy}-ih/zoom/2':d=352:s=1280x{h}:fps=20,crop=1280:720,format=yuv420p"
        )
        dest = cache / f"{i}.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(cache / photographs[number]),
                "-vf",
                vf,
                "-frames:v",
                "352",
                "-c:v",
                "libx264",
                "-crf",
                "20",
                "-threads",
                "4",
                "-preset",
                "veryfast",
                str(dest),
            ],
            check=True,
        )
    (cache / "clips.txt").write_text(
        "".join(f"file '{i}.mp4'\n" for i in range(len(segments))), encoding="ascii"
    )
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "concat",
            "-safe",
            "1",
            "-i",
            str(cache / "clips.txt"),
            "-i",
            str(cache / "radio.ogg"),
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "96k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(root / "demo.mp4"),
        ],
        check=True,
    )
