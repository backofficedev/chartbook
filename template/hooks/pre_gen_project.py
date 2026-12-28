#!/usr/bin/env python
"""Pre-generation hook for validating cookiecutter inputs."""

import re
import sys

# Validate project_slug is a valid Python identifier
project_slug = "{{ cookiecutter.project_slug | replace('\\', '\\\\') | replace('"', '\\"') }}"

if not re.match(r"^[a-z][a-z0-9_]*$", project_slug):
    print(f"ERROR: '{project_slug}' cannot be the project's folder name.")
    print("The folder name (the second question) must:")
    print("  - Start with a lowercase letter")
    print("  - Contain only lowercase letters, numbers, and underscores")
    # What the second question offered, made from the first answer
    suggested = "{% set slug = (cookiecutter.project_name | slugify(separator='_'))[:100].rstrip('_') %}{% set taken = slug in ('con', 'prn', 'aux', 'nul', 'base', 'root') or (slug[:3] in ('com', 'lpt') and slug[3:] | length == 1 and slug[3:].isdigit()) %}{{ slug if slug[:1].isalpha() and not taken else ('project_' ~ slug).rstrip('_') }}"
    if suggested != project_slug and re.match(r"^[a-z][a-z0-9_]*$", suggested):
        print(f"Nothing was created. Run it again and press Enter at the second question to take '{suggested}'.")
    else:
        print("Nothing was created. Run it again and type a folder name like 'my_project' at the second question.")
    sys.exit(1)

# Validate email format (basic check)
author_email = "{{ cookiecutter.author_email | replace('\\', '\\\\') | replace('"', '\\"') }}"
if author_email and "@" not in author_email:
    print(f"WARNING: '{author_email}' doesn't look like a valid email address.")

# Validate environment manager compatibility with R scripts
include_r_scripts = "{{ cookiecutter.include_r_scripts }}"
environment_manager = "{{ cookiecutter.environment_manager }}"

if include_r_scripts.lower() in ("y", "yes", "true", "1") and environment_manager in ["pip", "uv"]:
    print("ERROR: R scripts require conda or pixi for R package management.")
    print("Please choose 'conda' or 'pixi' as your environment manager.")
    sys.exit(1)

# A version Python has, that ChartBook runs on and that the environment's packages are made for
python_version = "{{ cookiecutter.python_version | replace('\\', '\\\\') | replace('"', '\\"') }}"
minor = re.match(r"^3\.(\d+)$", python_version)
if not minor or int(minor[1]) < 10:
    print(f"ERROR: '{python_version}' is not a Python version this template can use. Type two numbers, such as 3.12: 3.10 or later.")
    print("Nothing was created.")
    sys.exit(1)
if int(minor[1]) > 13 and environment_manager in ("conda", "pixi"):
    print(f"ERROR: the versions of the packages that the {environment_manager} environment names are not made for Python {python_version}.")
    print("Nothing was created. Choose Python 3.13 or earlier, or uv or pip.")
    sys.exit(1)
wants_crsp = "{{ cookiecutter.include_crsp_stock }}" == "True" or "{{ cookiecutter.include_crsp_compustat }}" == "True"
if int(minor[1]) > 13 and wants_crsp:
    print(f"ERROR: the `wrds` package, which reads CRSP, needs a pandas that is not made for Python {python_version}.")
    print("Nothing was created. Choose Python 3.13 or earlier, or leave out the CRSP data.")
    sys.exit(1)

print(f"Creating project: {project_slug}")
