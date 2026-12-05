## Chart Specs

| Chart Name             | {{name | cell}}                                          |
|------------------------|------------------------------------------------------------|
| Chart ID               | {{chart_id | cell}}                                               |
{% if tags %}| Tags                   | {{tags | join(', ') | cell}}                                      |
{% endif %}{% if start_date %}| Data Series Start Date | {{start_date | cell}}                                             |
{% endif %}{% if frequency %}| Data Frequency         | {{frequency | cell}}                                              |
{% endif %}{% if observation_period %}| Observation Period     | {{observation_period | cell}}                                     |
{% endif %}{% if release_lag %}| Lag in Data Release    | {{release_lag | cell}}                                            |
{% endif %}{% if release_timing %}| Data Release Timing    | {{release_timing | cell}}                                         |
{% endif %}{% if seasonal_adjustment %}| Seasonal Adjustment    | {{seasonal_adjustment | cell}}                                    |
{% endif %}{% if units %}| Units                  | {{units | cell}}                                                  |
{% endif %}{% if series %}| Data Series            | {{series | join(', ') | cell}}                                            |
{% endif %}| HTML Chart             | [HTML](../download_chart/{{pipeline_id | replace('/', '--')}}/{{chart_id | cell}}.html)    |
{% if excel_chart_exists %}| Excel Chart             | [Excel]({{excel_chart_download_path}})    |{% endif %}

## Dataframe Manifest

{% include "dataframe_manifest.md" %}

## Pipeline Manifest

{% include "pipeline_manifest.md" %}
