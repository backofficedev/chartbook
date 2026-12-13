---
date: "{{chart_date | yaml_escape}}"
{% if dataframe_manifest.sources %}tags: "{{dataframe_manifest.sources | join(', ') | yaml_escape}}"
{% endif %}{% if tags %}category: "{{tags | join(', ') | yaml_escape}}"
{% endif %}---

# {{name}}

```{raw} html
<span class="rp-dek-mark" hidden></span>
```
{{description}}

{% include "freshness.md" %}

:::{container} rp-figure
```{raw} html
<p class="rp-figure-title"><span class="rp-figure-label">Figure</span> {{ name | e | replace('`', '&#96;') | replace('\r', '') | replace('\n', ' ') }}</p>
<div class="rp-figure-frame"><iframe src="../../_static/{{pipeline_id | replace('/', '--')}}/{{chart_id}}.html" height="500px" width="100%" sandbox="allow-scripts" title="{{ name | e | replace('`', '&#96;') | replace('\r', '') | replace('\n', ' ') }}"></iframe></div>
{% if dataframe_manifest.sources %}<p class="rp-figure-source"><span class="rp-figure-source-label">{% if dataframe_manifest.sources | length > 1 %}Sources{% else %}Source{% endif %}:</span> {{ dataframe_manifest.sources | join(', ') | e | replace('`', '&#96;') | replace('\r', '') | replace('\n', ' ') }}</p>
{% endif %}```

[Full Screen Chart](../download_chart/{{pipeline_id | replace('/', '--')}}/{{chart_id}}.html)
:::

