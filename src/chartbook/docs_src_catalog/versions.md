# Versions 🕰️

{% macro version(v) %}{% if v.link %}<a href="{{ v.link }}"><code>{{ v.short }}</code>, made {{ v.made }}</a>{% else %}<code>{{ v.short }}</code>, made {{ v.made }}{% endif %} · store <code>{{ v.store|e }}</code>{% if v.tags %} · tagged {% for t in v.tags %}<code>{{ t|e }}</code>{% if not loop.last %}, {% endif %}{% endfor %}{% endif %}{% if v.built_by_run %} · built by <code>chartbook run</code>{% endif %}{% if v.pinned_by %} · pinned by {% for o in v.pinned_by %}<code>{{ o }}</code>{% if not loop.last %}, {% endif %}{% endfor %}{% endif %}{% if v.no_index %} · its index {{ v.no_index }}{% endif %}{% if v.let_through %} · {{ v.let_through }}{% endif %}{% endmacro %}

Every snapshot of every pipeline in the catalog's stores, newest first. A snapshot that changed nothing
is on the line of the one it matches.

The catalog's own pages show each pipeline as its newest snapshot records it. A snapshot has a site of
its own, rendered from its stored documents and built files with the data dictionary as it was then,
when it is its pipeline's newest, or pinned by a pipeline of the catalog, or tagged; it is linked here.
`chartbook catalog build --all-versions` renders a site for every snapshot.

{% for p in pipelines %}
## {{ p.name }}

`{{ p.id }}` · [its page]({{ p.readme }})

{% if p.groups %}
```{raw} html
<ul class="cb-versions">
{% for g in p.groups %}<li>{{ version(g.head) }}{% if g.changed %}<br>{{ g.changed }}{% endif %}{% if g.same %}<br>Nothing changed from {{ g.same|length }} earlier snapshot{% if g.same|length != 1 %}s{% endif %}: {% for v in g.same %}{{ version(v) }}{% if not loop.last %}; {% endif %}{% endfor %}{% endif %}</li>
{% endfor %}</ul>
```
{% else %}
No snapshot of it is in the store.
{% endif %}
{% endfor %}
