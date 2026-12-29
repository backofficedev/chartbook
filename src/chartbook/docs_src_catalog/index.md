---
myst:
  html_meta:
    "description lang=en": |
      Introduction to chartbook
html_theme.secondary_sidebar.remove: true
---

# {{manifest.project.name}}

<!-- <img src="../assets/logo.png" alt="logo" width="200px" class="bg-primary"> -->

Last updated: {sub-ref}`today`


::::{grid} 1 2 3 3

:::{grid-item-card}  📈 [Charts](cb/charts.md)
:link: cb/charts
:link-type: doc
Every chart of every pipeline, searchable by name, tag or source.
:::

:::{grid-item-card} 📊 [Dataframes](cb/dataframes.md)
:link: cb/dataframes
:link-type: doc
Browse dataframes that are produced by each pipeline, the dataframes that power the individual charts.
:::

{% if table_file_list %}
:::{grid-item-card} 🧮 [Tables](cb/tables.md)
:link: cb/tables
:link-type: doc
Browse the tables that pipelines publish, as their papers show them.
:::

{% endif %}
{% if claim_file_list %}
:::{grid-item-card} 💬 [Claims](cb/claims.md)
:link: cb/claims
:link-type: doc
Browse what the pipelines say of their results: each statement, the numbers in it, and who reviewed them.
:::

{% endif %}
{% if model_file_list %}
:::{grid-item-card} 🤖 [Models](cb/models.md)
:link: cb/models
:link-type: doc
Browse the trained models that pipelines produce: what each was trained on, and how it scores.
:::

{% endif %}
{% if files_file_list %}
:::{grid-item-card} 🗂️ [Files](cb/files.md)
:link: cb/files
:link-type: doc
Browse the files that pipelines keep as they are, whatever is inside: archives, text, PDFs, images, arrays.
:::

{% endif %}
:::{grid-item-card}  🔌 [Pipelines](cb/pipelines.md)
:link: cb/pipelines
:link-type: doc
Browse the pipelines that power the generated dataframes and charts.
:::

:::{grid-item-card}  👋 [Contributing](contributing.md)
:link: contributing
:link-type: doc
Information about contributing to this catalog project.
:::

{% if has_versions %}
:::{grid-item-card}  🕰️ [Versions](cb/versions.md)
:link: cb/versions
:link-type: doc
Every snapshot of every pipeline in the stores: what changed in each, which pipeline pins it, and its own site as it was then for the newest, the pinned and the tagged.
:::

{% endif %}
{% if has_stores %}
:::{grid-item-card}  🗄️ [Stores](cb/stores.md)
:link: cb/stores
:link-type: doc
Where the snapshots are kept, whether each store can be reached, and how many it holds.
:::

{% endif %}
:::{grid-item-card}  🩺 [Diagnostics](cb/diagnostics.md)
:link: cb/diagnostics
:link-type: doc
View metadata quality reports and download CSV files that flag metadata gaps across pipelines, dataframes, and charts.
:::

::::

```{toctree}
:maxdepth: 2
:hidden:

cb/charts.md
cb/dataframes.md
{% if table_file_list %}cb/tables.md
{% endif %}{% if claim_file_list %}cb/claims.md
{% endif %}{% if model_file_list %}cb/models.md
{% endif %}{% if files_file_list %}cb/files.md
{% endif %}cb/pipelines.md
{% if has_versions %}cb/versions.md
{% endif %}{% if has_stores %}cb/stores.md
{% endif %}cb/diagnostics.md
contributing.md
```
