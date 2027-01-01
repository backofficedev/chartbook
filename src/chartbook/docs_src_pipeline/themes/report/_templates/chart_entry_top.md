---
date: "{{chart_date | yaml_escape}}"
{% if dataframe_manifest.sources %}tags: "{{dataframe_manifest.sources | join(', ') | yaml_escape}}"
{% endif %}{% if tags %}category: "{{(tag_pages or tags) | join(', ') | yaml_escape}}"
{% endif %}---

# {{name | heading}}

```{raw} html
<span class="rp-dek-mark" hidden></span>
```
{{description}}

{% include "freshness.md" %}

:::{container} rp-figure
{% if chart_said %}{{ chart_said }}
{% else %}```{raw} html
<p class="rp-figure-title"><span class="rp-figure-label">Figure</span> {{ name | e | replace('`', '&#96;') | replace('\r', '') | replace('\n', ' ') }}</p>
{% if chart_kind == "image" %}<div class="rp-figure-frame"><img src="../../_static/{{pipeline_id | replace('/', '--')}}/{{chart_id}}{{chart_ext | default('.html')}}" alt="{{ name | e | replace('`', '&#96;') | replace('\r', '') | replace('\n', ' ') }}" style="max-width: 100%; height: auto;"></div>
{% elif chart_kind == "pdf" %}<div class="rp-figure-frame"><iframe src="../../_static/{{pipeline_id | replace('/', '--')}}/{{chart_id}}{{chart_ext | default('.html')}}" height="500px" width="100%" title="{{ name | e | replace('`', '&#96;') | replace('\r', '') | replace('\n', ' ') }}"></iframe></div>
{% elif chart_kind == "pdf_link" %}<div class="rp-figure-frame"><a href="../../_static/{{pipeline_id | replace('/', '--')}}/{{chart_id}}{{chart_ext | default('.html')}}" target="_blank" rel="noopener noreferrer">Open PDF chart</a></div>
{% else %}<div class="rp-figure-frame"><iframe src="../../_static/{{pipeline_id | replace('/', '--')}}/{{chart_id}}{{chart_ext | default('.html')}}" height="500px" width="100%" sandbox="allow-scripts" title="{{ name | e | replace('`', '&#96;') | replace('\r', '') | replace('\n', ' ') }}"></iframe></div>
{% endif %}{% if caption %}<p class="rp-figure-source"><span class="rp-figure-source-label">Note:</span> {{ caption | e | replace('`', '&#96;') | replace('\r', '') | replace('\n', ' ') }}</p>
{% endif %}{% if sources_line %}<p class="rp-figure-source">{{ sources_line | e | replace('`', '&#96;') | replace('\r', '') | replace('\n', ' ') }}</p>
{% endif %}```

[Full Screen Chart](../download_chart/{{pipeline_id | replace('/', '--')}}/{{chart_id}}{{chart_ext | default('.html')}})
{% endif %}
:::

