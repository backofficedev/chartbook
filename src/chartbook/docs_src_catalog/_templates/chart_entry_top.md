---
date: "{{chart_date | yaml_escape}}"
{% if dataframe_manifest.sources %}tags: "{{dataframe_manifest.sources | join(', ') | yaml_escape}}"
{% endif %}{% if tags %}category: "{{tags | join(', ') | yaml_escape}}"
{% endif %}---

# Chart: {{name}}
{{description}}

{% include "freshness.md" %}

## Chart
```{raw} html
<iframe src="../../_static/{{pipeline_id | replace('/', '--')}}/{{chart_id}}.html" height="500px" width="100%" sandbox="allow-scripts"></iframe>
{% if dataframe_manifest.sources %}
<p style="text-align: center;">Sources: {{dataframe_manifest.sources | map('e') | join(', ') | replace('`', '&#96;')}}</p>
{% endif %}```
[Full Screen Chart](../download_chart/{{pipeline_id | replace('/', '--')}}/{{chart_id}}.html)

