# Models 🤖

{% for page in model_pages %}- [{{ page.title | link_text }}]({{ page.link }}) · `{{ page.pipeline }}`
{% endfor %}
