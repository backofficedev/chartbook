---
date: "{{chart_date | yaml_escape}}"
{% if chart_sources %}tags: "{{chart_sources | join(', ') | yaml_escape}}"
{% endif %}{% if tags %}category: "{{(tag_pages or tags) | join(', ') | yaml_escape}}"
{% endif %}---

# Chart: {{name | heading}}
{{description}}

{% include "freshness.md" %}

## Chart
{% if chart_said %}{{ chart_said }}
{% else %}```{raw} html
{% if chart_kind == "image" %}<img src="../../_static/{{pipeline_id | replace('/', '--')}}/{{chart_id}}{{chart_ext | default('.html')}}" alt="{{ name | e }}" style="max-width: 100%; height: auto;">
{% elif chart_kind == "pdf" %}<iframe src="../../_static/{{pipeline_id | replace('/', '--')}}/{{chart_id}}{{chart_ext | default('.html')}}" height="500px" width="100%"></iframe>
{% elif chart_kind == "pdf_link" %}<a href="../../_static/{{pipeline_id | replace('/', '--')}}/{{chart_id}}{{chart_ext | default('.html')}}" target="_blank" rel="noopener noreferrer">Open PDF chart</a>
{% else %}<iframe src="../../_static/{{pipeline_id | replace('/', '--')}}/{{chart_id}}{{chart_ext | default('.html')}}" height="500px" width="100%" sandbox="allow-scripts"></iframe>
{% endif %}{% if caption %}
<p style="text-align: center;">Note: {{caption | e | replace('`', '&#96;') | replace('\n', ' ')}}</p>{% endif %}{% if sources_line %}
<p style="text-align: center;">{{sources_line | e | replace('`', '&#96;')}}</p>
{% endif %}```
[Full Screen Chart](../download_chart/{{pipeline_id | replace('/', '--')}}/{{chart_id}}{{chart_ext | default('.html')}})
{% endif %}