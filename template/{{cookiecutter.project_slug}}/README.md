{% set run = {'uv': 'uv run ', 'pixi': 'pixi run '}.get(cookiecutter.environment_manager, '') %}{{ cookiecutter.project_name }}
{{ '=' * cookiecutter.project_name|length }}

## About this project

{{ cookiecutter.project_description }}

## Quick Start

The quickest way to run code in this repo is to use the following steps.
{% if cookiecutter.include_latex_reports %}
To compile the LaTeX reports you need TexLive (or another LaTeX distribution) installed on your computer and available in your path.
You can do this by downloading and installing it from here ([windows](https://tug.org/texlive/windows.html#install)
and [mac](https://tug.org/mactex/mactex-download.html) installers). Without it, the rest of the project
still builds, and the build says that the reports were not compiled.
{% endif %}
{% if cookiecutter.environment_manager == "pip" %}
First, create a virtual environment and activate it:
```bash
python3 -m venv .venv
source .venv/bin/activate
```
On Windows, the lines are `python -m venv .venv` and `.venv\Scripts\activate` (in Git Bash, `source .venv/Scripts/activate`).
If PowerShell says that running scripts is disabled on this system, type `Set-ExecutionPolicy -Scope Process RemoteSigned` first, which holds for that window alone.

Then install the dependencies:
```bash
pip install -r requirements.txt
```
{% elif cookiecutter.environment_manager == "uv" %}
This project uses [uv](https://docs.astral.sh/uv/) for dependency management. First, install uv if you haven't already:
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```
That is for macOS and Linux; for Windows, see the link above.

`uv run` creates and syncs `.venv` automatically when needed—no separate install or activation step is required.
{% elif cookiecutter.environment_manager == "conda" %}
First, you must have the `conda` package manager installed (e.g., via Anaconda). However, I recommend using `mamba`, via [miniforge](https://github.com/conda-forge/miniforge) as it is faster and more lightweight than `conda`.

Create and activate the conda environment:
```bash
conda env create -f environment.yml
conda activate {{ cookiecutter.project_slug }}
```
{% elif cookiecutter.environment_manager == "pixi" %}
This project uses [pixi](https://pixi.sh/) for dependency management. First, install pixi if you haven't already:
```bash
curl -fsSL https://pixi.sh/install.sh | bash
```
Then install the dependencies:
```bash
pixi install
```
{% endif %}
{% if cookiecutter.include_chartbook %}Install the `chartbook` command, once on your computer:
```bash
uv tool install chartbook-cli
```
Without uv: `pipx install chartbook-cli`{% if cookiecutter.environment_manager == "conda" %}, or `pip install chartbook-cli` in the conda environment{% endif %}.

{% endif %}Finally, run the project tasks:
```bash
{% if cookiecutter.include_chartbook %}{% if cookiecutter.environment_manager == "pixi" %}pixi run chartbook run{% elif cookiecutter.environment_manager == "uv" %}uv run chartbook run{% else %}chartbook run{% endif %}{% else %}{% if cookiecutter.environment_manager == "pixi" %}pixi run doit{% elif cookiecutter.environment_manager == "uv" %}uv run doit{% else %}doit{% endif %}{% endif %}
```
{% if cookiecutter.include_chartbook %}`chartbook run` runs `doit` (every task in `dodo.py` but the tests), whose final task renders
the documentation site into `docs/`. Open it with `{{ run }}chartbook docs open`.

If `chartbook.toml` declares dataframes, the run also writes `chartbook.lock`, a fingerprint of each one's data. Commit it, so that
anyone who builds the project can check that they got the same rows. To let other projects read this build, commit everything and
type `{{ run }}chartbook snapshot`.

{% endif %}And that's it!
{% if cookiecutter.include_r_scripts %}

### Running R Code

This project includes R code. The R dependencies are managed alongside Python dependencies.
{% if cookiecutter.environment_manager == "conda" %}
The `environment.yml` file includes R packages. After creating the conda environment, R will be available.
{% elif cookiecutter.environment_manager == "pixi" %}
The `pixi.toml` file includes R packages. After running `pixi install`, R will be available.
{% endif %}
The R tasks in `dodo.py` run with the others, so the commands above run the R code too.
{% endif %}

### Other commands

#### Unit Tests

You can run the unit tests with the following command:
```
{% if cookiecutter.environment_manager == "pixi" %}pixi run test{% elif cookiecutter.environment_manager == "uv" %}uv run pytest{% else %}pytest{% endif %}
```
`{{ run }}doit run_pytest` runs the same tests as a task, and saves the results in `_output`.
A plain `{{ run }}doit` does not run them.
{% if cookiecutter.include_chartbook %}
You can render the documentation site, without running anything, with:
```
{{ run }}chartbook docs build
```
`{{ run }}chartbook run` runs `doit`, including its final documentation task, and `{{ run }}chartbook run --check`
says what `chartbook.toml` is missing.
{% endif %}

#### Setting Environment Variables

You can [export your environment variables](https://stackoverflow.com/questions/43267413/how-to-set-environment-variables-from-env-file)
from your `.env` files like so, if you wish. This can be done easily in a Linux or Mac terminal with the following commands (`set -a` exports every variable that is set after it):
```bash
set -a
source .env
set +a
```
On Windows (PowerShell):
```powershell
Get-Content .env | ForEach-Object { if ($_ -match '^([^=]+)=(.*)$') { [Environment]::SetEnvironmentVariable($matches[1], $matches[2], 'Process') } }
```

### Formatting

This project uses [Ruff](https://docs.astral.sh/ruff/) for linting and formatting Python code.

```bash
{{ run }}ruff check . --fix
{{ run }}ruff format .
```

Or format, sort the imports, and fix what can be fixed:
```bash
{{ run }}ruff format .
{{ run }}ruff check --select I --fix .
{{ run }}ruff check --fix .
```

- `ruff check --fix` applies safe auto-fixes for linting violations
- `ruff format` formats code similar to Black
- `--select I` targets only import sorting rules (isort-compatible)

### General Directory Structure

 - The `assets` folder is used for things like hand-drawn figures or other
   pictures that were not generated from code. These things cannot be easily
   recreated if they are deleted.

 - The `_output` folder, on the other hand, contains dataframes and figures that are
   generated from code. The entire folder should be able to be deleted, because
   the code can be run again, which would again generate all of the contents.

 - The `data_manual` is for data that cannot be easily recreated. This data
   should be version controlled. Anything in the `_data` folder or in
   the `_output` folder should be able to be recreated by running the code
   and can safely be deleted.

 - I'm using the `doit` Python module as a task runner. It works like `make` and
   the associated `Makefile`s. To rerun the code, type `{{ run }}doit` in the project's
   folder, where `dodo.py` is (see https://pydoit.org/). Note that doit is very flexible and can be used to run code
   commands from the command prompt, thus making it suitable for projects that
   use scripts written in multiple different programming languages.

 - I'm using the `.env` file as a container for absolute paths that are private
   to each collaborator in the project. You can also use it for private
   credentials, if needed. It should not be tracked in Git. That is all it
   holds: secrets and machine facts (API keys, `WRDS_USERNAME`, `DATA_DIR`).
   Anything that changes what is computed lives in a committed file, so that
   two people with different `.env` files who build the same commit get the
   same bytes. The data window, `START_DATE` and `END_DATE`, is committed in
   `src/settings.py`; `END_DATE` is the pipeline's cutoff, and moving it is a
   commit.

### Data and Output Storage

I'll often use a separate folder for storing data. Any data in the data folder
can be deleted and recreated by rerunning the PyDoit command (the pulls are in
the dodo.py file). Any data that cannot be automatically recreated should be
stored in the "data_manual" folder. Because of the risk of manually-created data
getting changed or lost, I prefer to keep it under version control if I can.
Thus, data in the "_data" folder is excluded from Git (see the .gitignore file),
while the "data_manual" folder is tracked by Git.

Output is stored in the "_output" directory. This includes dataframes, charts, and
rendered notebooks. The `.gitignore` file excludes it from Git too. When the output is
small enough, you can take the `/_output/*` line out of `.gitignore` and keep it under
version control, to see how the results change as the analysis progresses.

Of course, the _data directory and _output directory can be kept elsewhere on the
machine. To make this easy, I always include the ability to customize these
locations by defining the path to these directories in environment variables,
which I intend to be defined in the `.env` file, though they can also simply be
defined on the command line or elsewhere. The `settings.py` is responsible for
loading these environment variables and doing some preprocessing on them.
The `settings.py` file is the entry point for all other scripts to these
definitions. That is, all code that references these variables and others are
loaded with `from settings import config`.

### Naming Conventions

 - **`pull_` vs `load_`**: Files or functions that pull data from an external
 data source are prepended with `pull_`, as in `pull_fred.py`. Functions that
 load data that has been cached in the `_data` folder are prepended with `load_`.
 For example, inside of the `pull_CRSP_Compustat.py` file there is both a
 `pull_compustat` function and a `load_compustat` function. The first pulls from
 the web, whereas the other loads cached data from the "_data" directory.


### Dependencies and Virtual Environments
{% if cookiecutter.environment_manager == "pip" %}
#### Working with `pip` requirements

This project uses `pip` with a virtual environment. Install requirements with:
```bash
pip install -r requirements.txt
```

To update the requirements file after adding new packages:
```bash
pip freeze > requirements.txt
```
{% elif cookiecutter.environment_manager == "uv" %}
#### Working with `uv`

This project uses [uv](https://docs.astral.sh/uv/) for fast, reliable Python package management. Dependencies are defined in `pyproject.toml` and locked in `uv.lock`, which the first `uv run` makes. Commit both.

`uv run` creates and syncs `.venv` automatically:
```bash
{% if cookiecutter.include_chartbook %}uv run chartbook run{% else %}uv run doit{% endif %}
```

To add a new dependency:
```bash
uv add <package-name>
```

To update all dependencies:
```bash
uv lock --upgrade
uv sync
```
{% elif cookiecutter.environment_manager == "conda" %}
#### Working with `conda` environments

This project uses conda for environment management. The dependencies are stored in `environment.yml`.

To create/update the environment:
```bash
conda env create -f environment.yml
```

To update one that is there already:
```bash
conda env update -f environment.yml
```

To activate the environment:
```bash
conda activate {{ cookiecutter.project_slug }}
```

To export the current environment:
```bash
conda env export > environment.yml
```

**Tip:** Consider using `mamba` instead of `conda` for faster package resolution. Install via [miniforge](https://github.com/conda-forge/miniforge).
{% elif cookiecutter.environment_manager == "pixi" %}
#### Working with `pixi`

This project uses [pixi](https://pixi.sh/) for fast, reproducible environment management. Dependencies are defined in `pixi.toml`.

To install/update dependencies:
```bash
pixi install
```

To add a new dependency:
```bash
pixi add <package-name>
```

To run commands in the environment:
```bash
pixi run <command>
```

These tasks are defined already:
```bash
pixi run test
pixi run format
```
{% endif %}
