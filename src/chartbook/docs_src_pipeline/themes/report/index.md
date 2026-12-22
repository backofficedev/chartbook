# {{pipeline_manifest.project.name}}

::::::{container} rp-titlepage
{% if pipeline_manifest.project.description %}
```{raw} html
<p class="rp-abstract"><span class="rp-abstract-label">Abstract</span>{{ pipeline_manifest.project.description | e | replace('`', '&#96;') | replace('\r', '') | replace('\n', ' ') }}</p>
```
{% endif %}

{% include "freshness.md" %}

Last updated: {sub-ref}`today`
{% if version %}
**A snapshot of this pipeline:** commit `{{ version.short }}`, made {{ version.made }}. Its owner declared it ready; the write-ups, the data dictionary and the data are as they were then.
{% endif %}
::::::

## Contents

```{raw} html
<span class="rp-contents-mark" hidden></span>
```

{% if index_toc_content %}
{{ index_toc_content }}
{% elif site_pages_list %}
```{toctree}
:maxdepth: 2
:caption: Site Pages
{{ site_pages_list | join("\n")}}
```
{% endif %}

```{toctree}
:maxdepth: 1
:caption: Notebooks
{{ notebook_list | join("\n")}}
```

{% if notes_list %}
```{toctree}
:maxdepth: 1
:caption: Notes
{{ notes_list | join("\n")}}
```
{% endif %}

```{toctree}
:maxdepth: 1
:caption: Charts
cb/charts.md
```

```{postlist}
:format: "{title}"
```

```{toctree}
:maxdepth: 1
:caption: Dataframes
{{dataframe_file_list | sort | join("\n")}}
```

{% if table_file_list %}
```{toctree}
:maxdepth: 1
:caption: Tables
{{table_file_list | sort | join("\n")}}
```
{% endif %}

{% if claim_file_list %}
```{toctree}
:maxdepth: 1
:caption: Claims
{{claim_file_list | sort | join("\n")}}
```
{% endif %}

{% if model_file_list %}
```{toctree}
:maxdepth: 1
:caption: Models
{{model_file_list | sort | join("\n")}}
```
{% endif %}

{% if files_file_list %}
```{toctree}
:maxdepth: 1
:caption: Files
{{files_file_list | sort | join("\n")}}
```
{% endif %}

{% include "pipeline_dependencies.md" %}

## Pipeline Specs
{% include "pipeline_manifest.md" with context %}

{{readme_text}}
