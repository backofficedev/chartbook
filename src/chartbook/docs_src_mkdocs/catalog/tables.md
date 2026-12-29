# Tables 🧮

{% for page in table_pages %}- [{{ page.title | link_text }}]({{ page.link }}) · `{{ page.pipeline }}`
{% endfor %}
