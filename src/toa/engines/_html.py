import mistune


def get_html_converter():
    renderer = mistune.HTMLRenderer(escape=False)
    md = mistune.Markdown(
        renderer,
        plugins=[
            # format plugins
            # mistune.plugins.import_plugin('formatting')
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
        ],
    )
    return md


html_converter = get_html_converter()
