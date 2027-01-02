## Chart Specs

| Chart Name             | {{name | name | cell}}                                          |
|------------------------|------------------------------------------------------------|
| Chart ID               | {{chart_id | literal}}                                               |
{% if tags %}| Tags                   | {{tags | join(', ') | cell}}                                      |
{% endif %}{% if start_date %}| Data Series Start Date | {{start_date | cell}}                                             |
{% endif %}{% if frequency %}| Data Frequency         | {{frequency | cell}}                                              |
{% endif %}{% if observation_period %}| Observation Period     | {{observation_period | cell}}                                     |
{% endif %}{% if release_lag %}| Lag in Data Release    | {{release_lag | cell}}                                            |
{% endif %}{% if release_timing %}| Data Release Timing    | {{release_timing | cell}}                                         |
{% endif %}{% if seasonal_adjustment %}| Seasonal Adjustment    | {{seasonal_adjustment | cell}}                                    |
{% endif %}{% if units %}| Units                  | {{units | cell}}                                                  |
{% endif %}{% if series %}| Data Series            | {{series | join(', ') | cell}}                                            |
{% elif lines_said %}| Data Series            | {{lines_said | cell}}                                            |
{% endif %}{% if not chart_said %}| Chart File             | [{{ (chart_ext | default('.html'))[1:] | upper }}](../download_chart/{{pipeline_id | replace('/', '--')}}/{{chart_id | cell}}{{chart_ext | default('.html')}})    |
{% endif %}{% if excel_chart_exists %}| Excel Chart             | [Excel]({{excel_chart_download_path}})    |{% endif %}

{% if depends_on_inputs %}
## Inputs

{% for inp in depends_on_inputs %}{% if inp.unpublished %}- `{{inp.label}}` *(unpublished)*
{% elif inp.link %}- [`{{inp.label}}`]({{inp.link}})
{% else %}- `{{inp.label}}`
{% endif %}{% endfor %}{% endif %}{% if dataframe_manifest %}
## Dataframe Manifest

{% include "dataframe_manifest.md" %}
{% endif %}
## Pipeline Manifest

{% include "pipeline_manifest.md" %}
