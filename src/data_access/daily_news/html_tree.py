"""A small, read-only HTML tree with a minimal CSS-selector subset, for
the issuer news-page source (issuer_news_page.py). Stdlib only
(html.parser): no new dependency.

Selector subset, enough to point at one list item and its title, date,
link and category, and no more:

- compound selectors: `tag`, `.class`, `#id`, `[attr]`, `[attr=value]`,
  `[attr^=value]`, `[attr*=value]`, combined (`li.news-item[data-x]`);
- the descendant combinator (a space) and the child combinator (`>`);
- comma-separated alternatives.

Anything else (pseudo-classes, sibling combinators) is a configuration
error and raises SelectorError at registry-validation time, never at
fetch time with a half-parsed page.

The tree is built leniently, as browsers do for the common cases:
void elements never take children, an unmatched end tag is ignored, and
a new <li>/<p>/<dt>/<dd>/<tr>/<td>/<th>/<option> closes an open one of
the same family. Text inside <script>, <style> and <template> is
dropped."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

_VOID = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
    "param", "source", "track", "wbr",
})
_NO_TEXT = frozenset({"script", "style", "template", "noscript"})
# A start tag of the key closes an open element of any tag in the value,
# up to the nearest enclosing element of the stop set.
_IMPLIED_END: dict[str, frozenset[str]] = {
    "li": frozenset({"li"}),
    "p": frozenset({"p"}),
    "dt": frozenset({"dt", "dd"}),
    "dd": frozenset({"dt", "dd"}),
    "tr": frozenset({"tr", "td", "th"}),
    "td": frozenset({"td", "th"}),
    "th": frozenset({"td", "th"}),
    "option": frozenset({"option"}),
}
_IMPLIED_END_STOP = frozenset({"ul", "ol", "dl", "table", "tbody", "thead", "tfoot", "select", "div", "section"})
_WHITESPACE_RE = re.compile(r"\s+")
# Elements that start a new line when rendered: their text never runs
# into a neighbour's ("Nationwide<br>The third" reads "Nationwide The
# third", as on screen). Inline elements join with no space, as on screen.
_BLOCK = frozenset({
    "address", "article", "aside", "blockquote", "dd", "div", "dl", "dt", "figcaption", "figure", "footer",
    "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section",
    "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
})


class SelectorError(ValueError):
    """A selector outside the supported subset."""


@dataclass(eq=False)
class Node:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    parent: "Node | None" = None
    # Children in document order: Node or str (text).
    children: list["Node | str"] = field(default_factory=list)

    @property
    def classes(self) -> frozenset[str]:
        return frozenset((self.attrs.get("class") or "").split())

    def iter(self):
        """Every descendant element, in document order (not self)."""
        for child in self.children:
            if isinstance(child, Node):
                yield child
                yield from child.iter()

    def text(self) -> str:
        """All descendant text, whitespace collapsed to single spaces."""
        parts: list[str] = []
        self._collect_text(parts)
        return _WHITESPACE_RE.sub(" ", "".join(parts)).strip()

    def _collect_text(self, parts: list[str]) -> None:
        for child in self.children:
            if isinstance(child, str):
                parts.append(child)
            elif child.tag == "br":
                parts.append(" ")
            elif child.tag not in _NO_TEXT:
                block = child.tag in _BLOCK
                if block:
                    parts.append(" ")
                child._collect_text(parts)
                if block:
                    parts.append(" ")

    def select(self, selector: str) -> list["Node"]:
        """Descendants matching `selector`, in document order."""
        alternatives = compile_selector(selector)
        return [node for node in self.iter() if any(_matches(node, steps, self) for steps in alternatives)]

    def select_one(self, selector: str) -> "Node | None":
        found = self.select(selector)
        return found[0] if found else None


class _TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#document")
        self.stack: list[Node] = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        closes = _IMPLIED_END.get(tag)
        if closes:
            for index in range(len(self.stack) - 1, 0, -1):
                open_tag = self.stack[index].tag
                if open_tag in closes:
                    del self.stack[index:]
                    break
                if open_tag in _IMPLIED_END_STOP:
                    break
        node = Node(tag, {name.lower(): (value or "") for name, value in attrs}, parent=self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in _VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag.lower() not in _VOID and self.stack[-1].tag == tag.lower():
            self.stack.pop()

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data: str) -> None:
        self.stack[-1].children.append(data)


def parse_html(markup: str) -> Node:
    """The document root. Never raises on malformed markup."""
    builder = _TreeBuilder()
    builder.feed(markup)
    builder.close()
    return builder.root


# --- selectors -------------------------------------------------------------

_COMPOUND_RE = re.compile(
    r"""(?P<tag>[a-zA-Z][a-zA-Z0-9-]*|\*)?
        (?P<rest>(?:\.[\w-]+|\#[\w-]+|\[[^\]]+\])*)$""",
    re.VERBOSE,
)
_PART_RE = re.compile(r"\.([\w-]+)|#([\w-]+)|\[([^\]]+)\]")
_ATTR_RE = re.compile(r"""^\s*([\w:-]+)\s*(?:([\^*]?=)\s*(?:"([^"]*)"|'([^']*)'|([^\s"']+)))?\s*$""")


@dataclass(frozen=True)
class _Compound:
    tag: str | None
    ids: tuple[str, ...]
    classes: tuple[str, ...]
    attrs: tuple[tuple[str, str | None, str], ...]  # (name, operator or None, value)

    def matches(self, node: Node) -> bool:
        if self.tag is not None and node.tag != self.tag:
            return False
        if any(node.attrs.get("id") != wanted for wanted in self.ids):
            return False
        if self.classes and not set(self.classes) <= node.classes:
            return False
        for name, operator, value in self.attrs:
            actual = node.attrs.get(name)
            if actual is None:
                return False
            if operator == "=" and actual != value:
                return False
            if operator == "^=" and not actual.startswith(value):
                return False
            if operator == "*=" and value not in actual:
                return False
        return True


def _compile_compound(token: str) -> _Compound:
    match = _COMPOUND_RE.match(token)
    if match is None or not token:
        raise SelectorError(f"unsupported selector part: {token!r}")
    tag = match.group("tag")
    ids: list[str] = []
    classes: list[str] = []
    attrs: list[tuple[str, str | None, str]] = []
    rest = match.group("rest") or ""
    position = 0
    for part in _PART_RE.finditer(rest):
        if part.start() != position:
            raise SelectorError(f"unsupported selector part: {token!r}")
        position = part.end()
        if part.group(1):
            classes.append(part.group(1))
        elif part.group(2):
            ids.append(part.group(2))
        else:
            attr = _ATTR_RE.match(part.group(3))
            if attr is None:
                raise SelectorError(f"unsupported attribute selector: {part.group(0)!r}")
            value = next((v for v in attr.group(3, 4, 5) if v is not None), "")
            attrs.append((attr.group(1).lower(), attr.group(2), value))
    if position != len(rest):
        raise SelectorError(f"unsupported selector part: {token!r}")
    return _Compound(
        tag=None if tag in (None, "*") else tag.lower(),
        ids=tuple(ids), classes=tuple(classes), attrs=tuple(attrs),
    )


_Steps = tuple[tuple[str, _Compound], ...]  # (combinator before this step: "" | " " | ">", compound)


def compile_selector(selector: str) -> tuple[_Steps, ...]:
    """Raises SelectorError for anything outside the supported subset."""
    if not selector or not selector.strip():
        raise SelectorError("empty selector")
    alternatives: list[_Steps] = []
    for alternative in selector.split(","):
        tokens = re.findall(r"\[[^\]]*\]|>|[^\s>\[]+(?:\[[^\]]*\][^\s>\[]*)*|\s+", alternative.strip())
        steps: list[tuple[str, _Compound]] = []
        combinator = ""
        buffer = ""
        for token in tokens:
            if token.isspace():
                if buffer:
                    steps.append((combinator, _compile_compound(buffer)))
                    buffer, combinator = "", " "
                continue
            if token == ">":
                if buffer:
                    steps.append((combinator, _compile_compound(buffer)))
                    buffer = ""
                if not steps:
                    raise SelectorError(f"selector cannot start with '>': {selector!r}")
                combinator = ">"
                continue
            buffer += token
        if buffer:
            steps.append((combinator, _compile_compound(buffer)))
        elif combinator == ">":
            raise SelectorError(f"selector cannot end with '>': {selector!r}")
        if not steps:
            raise SelectorError(f"empty selector alternative in {selector!r}")
        if ":" in re.sub(r"\[[^\]]*\]", "", alternative):
            raise SelectorError(f"pseudo-classes are not supported: {selector!r}")
        alternatives.append(tuple(steps))
    return tuple(alternatives)


def _matches(node: Node, steps: _Steps, scope: Node) -> bool:
    """Right-to-left match of `steps` ending at `node`, with every
    ancestor step inside `scope` (scope itself excluded)."""
    combinator, compound = steps[-1]
    if not compound.matches(node):
        return False
    if len(steps) == 1:
        return True
    remaining = steps[:-1]
    ancestor = node.parent
    if combinator == ">":
        return ancestor is not None and ancestor is not scope and _matches(ancestor, remaining, scope)
    while ancestor is not None and ancestor is not scope:
        if _matches(ancestor, remaining, scope):
            return True
        ancestor = ancestor.parent
    return False
