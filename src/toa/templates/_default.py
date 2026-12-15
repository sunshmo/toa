from dataclasses import dataclass

from ..utils import OutputInfo


@dataclass(kw_only=True, frozen=True)
class TemplateInfo:
    html_content: str | None
    links: list[str]
    scripts: list[str]
    runs: list[str]

    @property
    def is_empty(self) -> bool:
        return all([
            self.html_content is None or self.html_content.strip() == '',
            len(self.links) == 0 and len(self.scripts) == 0 and len(self.runs) == 0,
        ])


def _render_mermaid(html_segment: str) -> str:
    """render mermaid"""
    import re

    html_content = re.sub(
        r'<pre><code class="language-mermaid">(.*?)</code></pre>',
        r'<div class="mermaid">\1</div>',
        html_segment,
        flags=re.DOTALL,
    )
    return html_content


def get_default_mermaid(html_segment: str) -> TemplateInfo:
    html_segment = _render_mermaid(html_segment)

    links: list[str] = []
    scripts: list[str] = []
    runs: list[str] = []

    scripts.append(
        '<script src="https://cdn.jsdelivr.net/npm/mermaid@11.15.0/dist/mermaid.min.js"></script>'
    )
    runs.append("<script>mermaid.initialize({ startOnLoad: true })</script>")
    return TemplateInfo(
        html_content=html_segment, links=links, scripts=scripts, runs=runs
    )


def get_default_highlight() -> TemplateInfo:
    links: list[str] = []
    scripts: list[str] = []
    runs: list[str] = []

    links.append(
        '<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/highlight.js@11.11.1/styles/github.min.css">'
    )
    scripts.append(
        '<script src="https://cdn.jsdelivr.net/gh/highlightjs/cdn-release@11.11.1/build/highlight.min.js"></script>'
    )
    runs.append("<script>hljs.highlightAll()</script>")
    return TemplateInfo(html_content=None, links=links, scripts=scripts, runs=runs)


def get_default_formula() -> TemplateInfo:
    links: list[str] = []
    scripts: list[str] = []
    runs: list[str] = []

    links.append(
        '<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.17.0/dist/katex.min.css">'
    )
    scripts.append(
        '<script src="https://cdn.jsdelivr.net/npm/katex@0.17.0/dist/katex.min.js"></script>'
    )
    scripts.append(
        '<script src="https://cdn.jsdelivr.net/npm/katex@0.17.0/dist/contrib/auto-render.min.js"></script>'
    )
    runs.append("<script>renderMathInElement(document.body)</script>")
    return TemplateInfo(html_content=None, links=links, scripts=scripts, runs=runs)


def get_template_info(
    html_segment: str, output_info: OutputInfo, **kwargs
) -> TemplateInfo:
    mermaid: bool | None = output_info.mermaid if output_info else False
    highlight: bool | None = output_info.highlight if output_info else False
    formula: bool | None = output_info.formula if output_info else False

    # Default to the original segment so wrappers never render "None"
    # when no optional feature (mermaid/highlight/formula) is enabled.
    html_content: str | None = html_segment
    links: list[str] = []
    scripts: list[str] = []
    runs: list[str] = []

    if mermaid:
        template_info = get_default_mermaid(html_segment)

        html_content = template_info.html_content
        links.extend(template_info.links)
        scripts.extend(template_info.scripts)
        runs.extend(template_info.runs)

    if highlight:
        template_info = get_default_highlight()

        links.extend(template_info.links)
        scripts.extend(template_info.scripts)
        runs.extend(template_info.runs)

    if formula:
        template_info = get_default_formula()

        links.extend(template_info.links)
        scripts.extend(template_info.scripts)
        runs.extend(template_info.runs)

    return TemplateInfo(
        html_content=html_content, links=links, scripts=scripts, runs=runs
    )


def default_html_wrapper(html_segment: str, output_info: OutputInfo, **kwargs) -> str:
    """
    The returned result is an HTML fragment.
    Using the default HTML template will return the complete HTML content,
    which can be rendered as needed using Mermaid, LaTeX, or a highlight effect similar to GitHub.

    Args:
        html_segment (str): The HTML fragment.
        output_info (OutputInfo): The output info.
        kwargs (dict): Additional keyword arguments.
            - `mermaid`: Enable Mermaid diagram rendering
            - `highlight`: Enable highlight
            - `formula`: Enable mathematical formula rendering
    """
    template_info = get_template_info(html_segment, output_info, **kwargs)

    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8" />
        {"\n".join(template_info.links)}
    </head><body>
    {template_info.html_content or html_segment}

    {"\n".join(template_info.scripts)}
    {"\n".join(template_info.runs)}
    </body></html>"""
