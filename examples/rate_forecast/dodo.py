"""Build the rate_forecast example. This file uses the `doit` Python package.

Four steps: pin what this pipeline reads from yield_curve, train the model
on the pinned copy, evaluate its forecasts (a table and a claim), and build
the documentation site.
"""

import shutil
import subprocess
from pathlib import Path

from chartbook import assets

DOIT_CONFIG = {
    "backend": "sqlite3",
    "dep_file": "./.doit-db.sqlite",
    "verbosity": 2,
}

LOCK_FILE = "./chartbook.lock"
METRICS_FILE = "./_output/rate_forecast_metrics.json"
#: What the evaluation writes that is committed in git
RESULTS = ["./tables/forecast_eval.toml", "./claims/forecast_vs_random_walk.toml"]


def pins_hold(task, values):
    """An uptodate check: whether `chartbook lock inputs --check` passes, so that `chartbook lock inputs` would change nothing."""
    chartbook = shutil.which("chartbook")
    return bool(chartbook) and subprocess.run([chartbook, "lock", "inputs", "--check"], capture_output=True).returncode == 0


def task_pin():
    """Freeze what this pipeline reads from the pipelines it depends on"""
    return {
        # Run while `chartbook lock inputs --check` fails: no lockfile, a dependency
        # it does not pin, or a pin the store lacks. `lock inputs` never moves a pin.
        # The first time, it pins yield_curve's newest snapshot, which is
        # made in yield_curve with `chartbook snapshot`; it never reads
        # yield_curve's folder. To pick up a newer snapshot, run
        # `chartbook lock inputs --update` by hand.
        "actions": ["chartbook lock inputs"],
        "targets": [LOCK_FILE],
        "uptodate": [pins_hold],
    }


def task_train_rate_forecast():
    """Train the example model on yield_curve's pinned data"""
    return {
        "actions": ["python ./src/train_rate_forecast.py"],
        # The lockfile is the dependency, not the data: the model is trained
        # again exactly when a pin moves, and not because yield_curve rebuilt
        "file_dep": ["./src/train_rate_forecast.py", LOCK_FILE],
        "targets": [assets.path("model/rate_forecast"), METRICS_FILE],
        "clean": True,
    }


def task_evaluate_forecasts():
    """Evaluate the forecast at three horizons: a table and a claim"""
    return {
        "actions": ["python ./src/evaluate_forecasts.py"],
        # Run again exactly when a pin moves, as the training is
        "file_dep": ["./src/evaluate_forecasts.py", LOCK_FILE],
        # The table's numbers and the claim's are committed; the .tex is built
        "targets": [assets.path("table/forecast_eval"), *RESULTS],
    }


def task_compile_sphinx_docs():
    """Compile the documentation site"""
    return {
        "actions": ["chartbook docs build -f"],
        "targets": ["./docs/index.html"],
        "file_dep": [
            "./README.md",
            "./chartbook.toml",
            LOCK_FILE,
            assets.path("model/rate_forecast"),
            METRICS_FILE,
            assets.path("table/forecast_eval"),
            *RESULTS,
            *sorted(path for path in Path("./docs_src").rglob("*") if path.is_file()),
        ],
        "clean": True,
    }
