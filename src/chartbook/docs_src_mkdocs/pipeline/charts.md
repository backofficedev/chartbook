# Chart List

{% if charts %}{% for page in charts %}- [{{ page.title | link_text }}]({{ page.link }}){% if page.description %}: {{ page.description }}{% endif %}
{% endfor %}{% else %}No charts are declared.
{% endif %}
