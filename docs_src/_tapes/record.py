"""The documentation's terminal recordings, made with VHS in Docker: one MP4 and one WebM each.

Run from the repository root, with Docker running and the network at hand:

    python docs_src/_tapes/record.py

Each ``*.tape`` here is a script of what is typed and when; ``_settings.tape`` is what they share.
They are recorded in an image of VHS with Python and this checkout's ChartBook (built into a
wheel here, so the recordings show the ChartBook of the checkout; ``--wheels`` gives others), and written to
``docs_src/_static/tapes/``, which the pages embed. Each runs in a container of its own, from
nothing: the Quickstart's files (``docs_src/_examples/quickstart/``) are all it is given. The
tutorial's tapes read a store and clones that are made beforehand: ``--store`` is a store that holds
snapshots of the tutorial's four pipelines, and ``--repos`` the folder their clones are in. Nothing
imports this.
"""

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "docs_src" / "_static" / "tapes"
IMAGE = "chartbook-vhs"


def build_image(wheels: Path | None = None) -> None:
    with tempfile.TemporaryDirectory(prefix="cbtapes-") as context:
        if wheels:
            for wheel in wheels.glob("chartbook*.whl"):
                shutil.copy(wheel, context)
        else:
            subprocess.run(["uv", "build", "--all-packages", "--wheel", "-o", context], cwd=ROOT, check=True)
        shutil.copy(HERE / "Dockerfile", context)
        subprocess.run(["docker", "build", "-q", "-t", IMAGE, context], check=True)


def record(tape: Path, store: Path | None = None, repos: Path | None = None) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    mounts = {
        HERE: "/tapes",
        ROOT / "docs_src" / "_examples" / "quickstart": "/src",
        OUT: "/out",
    }
    if store is not None:
        mounts[store.resolve()] = "/store"
    if repos is not None:
        mounts[repos.resolve()] = "/repos"
    ro_guests = {"/store", "/repos"}
    volumes = [
        arg for host, guest in mounts.items()
        for arg in ("-v", f"{host}:{guest}" + (":ro" if guest in ro_guests else ""))
    ]
    print(f"recording {tape.name}", flush=True)
    subprocess.run(["docker", "run", "--rm", *volumes, IMAGE, f"/tapes/{tape.name}"], check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--wheels", type=Path, help="A folder with the wheels of chartbook and chartbook-cli to record with, in place of the checkout's")
    parser.add_argument("--store", type=Path, help="Tutorial store directory to mount at /store inside the container")
    parser.add_argument("--repos", type=Path, help="Cloned tutorial repositories directory to mount at /repos inside the container")
    parser.add_argument("tapes", nargs="*", help="The tapes to record, by name (all if none)")
    arguments = parser.parse_args()
    build_image(arguments.wheels)
    tapes = [HERE / f"{name.removesuffix('.tape')}.tape" for name in arguments.tapes] or sorted(
        tape for tape in HERE.glob("*.tape") if not tape.name.startswith("_")
    )
    for tape in tapes:
        record(tape, store=arguments.store, repos=arguments.repos)


if __name__ == "__main__":
    main()
