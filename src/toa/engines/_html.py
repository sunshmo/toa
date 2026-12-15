from typing import cast

import mistune

_PLUGINS = [
    mistune.plugins.import_plugin("insert"),
    mistune.plugins.import_plugin("strikethrough"),
    mistune.plugins.import_plugin("mark"),
    mistune.plugins.import_plugin("superscript"),
    mistune.plugins.import_plugin("subscript"),
    mistune.plugins.import_plugin("abbr"),
    mistune.plugins.import_plugin("def_list"),
    mistune.plugins.import_plugin("footnotes"),
    # Math
    mistune.plugins.import_plugin("math"),
    mistune.plugins.import_plugin("ruby"),
    mistune.plugins.import_plugin("speedup"),
    mistune.plugins.import_plugin("spoiler"),
    mistune.plugins.import_plugin("table"),
    mistune.plugins.import_plugin("task_lists"),
    mistune.plugins.import_plugin("url"),
]


def get_html_converter(escape: bool = True):
    """Build a Markdown renderer.

    ``escape=True`` (default) renders raw HTML embedded in Markdown as
    visible text, so untrusted documents cannot inject markup into the
    preview page. Pass ``escape=False`` only for trusted sources.
    """
    renderer = mistune.HTMLRenderer(escape=escape)
    return mistune.Markdown(renderer, plugins=list(_PLUGINS))


# Safe-by-default shared renderer (back-compat name).
html_converter = get_html_converter()

_converters: dict[bool, mistune.Markdown] = {True: html_converter}


def render_markdown(content: str, *, escape: bool = True) -> str:
    """Render Markdown, escaping embedded raw HTML unless explicitly allowed."""
    md = _converters.get(escape)
    if md is None:
        md = _converters[escape] = get_html_converter(escape=escape)
    return cast(str, md(content))
