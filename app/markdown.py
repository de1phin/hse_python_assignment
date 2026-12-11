from markdown_it import MarkdownIt
from markupsafe import Markup

_parser = (
    MarkdownIt("commonmark", {"html": False, "breaks": True})
    .enable(["strikethrough", "table"])
    .disable("image")
)


def render_markdown(source: str) -> Markup:
    return Markup(_parser.render(source))
