"""Writes widgets.ipynb beside this file: saved ipywidgets 8 state, as Jupyter's "Save Widget State" writes it.

Written by hand, so that no kernel or ipywidgets is needed: linked sliders, a
dropdown and a checkbox, an HTML widget and an Output widget whose HTML tries to
run a script (it must not), a widget of another package and one whose state was
not saved (both must show as text). Run: python web/fixtures/make_widgets.py
"""
import json
from pathlib import Path

C, B, O = "@jupyter-widgets/controls", "@jupyter-widgets/base", "@jupyter-widgets/output"
state = {}
n = [0]


def mid():
    n[0] += 1
    return f"{n[0]:032x}"


def model(module, name, st, version="2.0.0"):
    key = mid()
    state[key] = {"model_module": module, "model_module_version": version, "model_name": name, "state": st}
    return key


def ref(key):
    return f"IPY_MODEL_{key}"


def layout(**kw):
    return model(B, "LayoutModel", kw)


def slider(desc, value):
    return model(C, "IntSliderModel", {"description": desc, "value": value, "min": 0, "max": 10,
                                        "layout": ref(layout()), "style": ref(model(C, "SliderStyleModel", {"description_width": ""}))})


a, b = slider("a", 3), slider("b", 3)
model(C, "LinkModel", {"source": [ref(a), "value"], "target": [ref(b), "value"]})
box = model(C, "VBoxModel", {"children": [ref(a), ref(b)], "layout": ref(layout())})

dropdown = model(C, "DropdownModel", {"_options_labels": ["Treasury", "Corporate", "Municipal"], "index": 1, "description": "Bonds",
                                       "layout": ref(layout()), "style": ref(model(C, "DescriptionStyleModel", {"description_width": ""}))})
check = model(C, "CheckboxModel", {"value": True, "description": "Seasonally adjusted", "indent": False,
                                    "layout": ref(layout()), "style": ref(model(C, "CheckboxStyleModel", {"description_width": ""}))})
hbox = model(C, "HBoxModel", {"children": [ref(dropdown), ref(check)], "layout": ref(layout())})

html = model(C, "HTMLModel", {
    "value": "<b>Bold text</b> from an HTML widget. <img src=x onerror=\"document.body.textContent='HANDLER RAN'\">",
    "layout": ref(layout()), "style": ref(model(C, "HTMLStyleModel", {"description_width": ""}))})

out = model(O, "OutputModel", {"layout": ref(layout()), "outputs": [
    {"output_type": "stream", "name": "stdout", "text": "printed inside an Output widget\n"},
    {"output_type": "display_data", "metadata": {}, "data": {
        "text/html": "<i>HTML inside an Output widget</i><script>document.body.textContent='SCRIPT RAN'</script>",
        "text/plain": "<IPython.core.display.HTML object>"}},
]}, version="1.0.0")

third = model("bqplot", "FigureModel", {"layout": ref(layout())}, version="^0.6.0")

notebook_state = {"version_major": 2, "version_minor": 0, "state": state}


def view(key, text):
    return {"output_type": "display_data", "metadata": {}, "data": {
        "application/vnd.jupyter.widget-view+json": {"model_id": key, "version_major": 2, "version_minor": 0},
        "text/plain": text}}


def code(src, outputs, count):
    return {"cell_type": "code", "execution_count": count, "metadata": {}, "source": src, "outputs": outputs}


cells = [
    {"cell_type": "markdown", "metadata": {}, "source": "# Widgets\n\nipywidgets drawn from the notebook's saved widget state. Move slider **a**: slider **b** follows (a `jslink`, which runs in the browser)."},
    code("a = widgets.IntSlider(description='a', value=3)\nb = widgets.IntSlider(description='b', value=3)\nwidgets.jslink((a, 'value'), (b, 'value'))\nwidgets.VBox([a, b])", [view(box, "VBox(children=(IntSlider(value=3, description='a', max=10), IntSlider(value=3, description='b', max=10)))")], 1),
    code("widgets.HBox([widgets.Dropdown(...), widgets.Checkbox(...)])", [view(hbox, "HBox(children=(Dropdown(...), Checkbox(...)))")], 2),
    {"cell_type": "markdown", "metadata": {}, "source": "An HTML widget and an Output widget. Their HTML is drawn; a script or a handler in it does not run."},
    code("widgets.HTML('<b>Bold text</b> ...')", [view(html, "HTML(value='<b>Bold text</b> ...')")], 3),
    code("out = widgets.Output()\nwith out:\n    print('printed inside an Output widget')\n    display(HTML('<i>HTML inside an Output widget</i>'))\nout", [view(out, "Output()")], 4),
    {"cell_type": "markdown", "metadata": {}, "source": "A widget of another package (bqplot) needs its code from the web: it shows as its text. So does a widget whose state was not saved."},
    code("bqplot.Figure(...)", [view(third, "Figure(fig_margin={'top': 60}, ...)")], 5),
    code("widgets.IntSlider()  # state not saved", [view("f" * 32, "IntSlider(value=0)")], 6),
]

notebook = {
    "cells": cells,
    "metadata": {
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
        "language_info": {"name": "python"},
        "widgets": {"application/vnd.jupyter.widget-state+json": notebook_state},
    },
    "nbformat": 4,
    "nbformat_minor": 5,
}
with open(Path(__file__).with_name("widgets.ipynb"), "w", encoding="utf-8", newline="\n") as f:
    json.dump(notebook, f, indent=1)
    f.write("\n")
