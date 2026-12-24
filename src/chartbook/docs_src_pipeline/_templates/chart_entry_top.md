---
date: "{{chart_date | yaml_escape}}"
{% if dataframe_manifest.sources %}tags: "{{dataframe_manifest.sources | join(', ') | yaml_escape}}"
{% endif %}{% if tags %}category: "{{tags | join(', ') | yaml_escape}}"
{% endif %}---

# Chart: {{name}}
{{description}}

{% include "freshness.md" %}

## Chart
{% if chart_kind == "svg_withheld" %}SVG chart withheld on untrusted store builds.
{% else %}```{raw} html
{% if chart_kind == "image" %}<img src="../../_static/{{pipeline_id | replace('/', '--')}}/{{chart_id}}{{chart_ext | default('.html')}}" alt="{{ name | e }}" style="max-width: 100%; height: auto;">
{% elif chart_kind == "pdf" %}<iframe src="../../_static/{{pipeline_id | replace('/', '--')}}/{{chart_id}}{{chart_ext | default('.html')}}" height="500px" width="100%"></iframe>
{% elif chart_kind == "pdf_link" %}<a href="../../_static/{{pipeline_id | replace('/', '--')}}/{{chart_id}}{{chart_ext | default('.html')}}" target="_blank" rel="noopener noreferrer">Open PDF chart</a>
{% else %}<iframe src="../../_static/{{pipeline_id | replace('/', '--')}}/{{chart_id}}{{chart_ext | default('.html')}}" height="500px" width="100%" sandbox="allow-scripts"></iframe>
{% endif %}{% if dataframe_manifest.sources %}
<p style="text-align: center;">Sources: {{dataframe_manifest.sources | map('e') | join(', ') | replace('`', '&#96;')}}</p>
{% endif %}```
[Full Screen Chart](../download_chart/{{pipeline_id | replace('/', '--')}}/{{chart_id}}{{chart_ext | default('.html')}})
{% endif %}