import html
import re

from bs4 import BeautifulSoup
from markdownify import MarkdownConverter

from universal.utils import get_unique_tag_set, log_element


class PFSRDConverter(MarkdownConverter):
    convert_u = MarkdownConverter.convert_i

    def convert_span(self, el, text, convert_as_inline):
        assert "title" in el.attrs, f"Not an action: {el}"
        action = el["title"]
        # [#] [##] [###] [-] [@]
        match action:
            case "Reaction":
                return "[@]"
            case "Free Action":
                return "[-]"
            case "Single Action":
                return "[#]"
            case "Two Actions":
                return "[##]"
            case "Three Actions":
                return "[###]"
            case _:
                raise AssertionError(f"Malformed action: {el}")

    def convert_li(self, el, text, convert_as_inline):
        result = "\n" + super().convert_li(el, text, convert_as_inline).replace("\n", "")
        return result


# Create shorthand method for conversion
def md(html, **options):
    return PFSRDConverter(**options).convert(html)


# String fields that are never prose and must pass through untouched. An
# effect's conditional is JSONPath: its '<=' would send it through
# markdownify, which escapes creature_type to creature\_type. Families embed
# into creatures, so every parser must skip it, not just monster_family.
NON_PROSE_KEYS = frozenset({"conditional"})


def _plain(text):
    """Normalise a tagless string the way md() normalises one with tags."""
    return html.unescape(re.sub(r"[ \t]{2,}|\t", " ", text))


def markdown_pass(struct, name, path, fxn_valid_tags=None):
    """Convert HTML string values to markdown, validating their tags."""

    def _validate_acceptable_tags(text, fxn_valid_tags):
        # Allowed tags: i, b, u, strong, ol, ul, li, br, table, tr, td, th, hr, sup.
        # NEVER add "div" or "p" to this set. Those tags indicate unparsed content
        # that must be stripped/unwrapped before reaching markdown validation.
        # The only exception is /license paths (OGL/ORC boilerplate) which has
        # explicit handling below, and fxn_valid_tags callbacks for parser-specific
        # tags (e.g. h2/h3 in equipment).
        validset = {
            "i",
            "b",
            "u",
            "strong",
            "ol",
            "ul",
            "li",
            "br",
            "table",
            "tr",
            "td",
            "th",
            "hr",
            "sup",
        }
        # License blocks contain OGL/ORC boilerplate with legitimate <b>, <p>,
        # and <div> tags for formatting — not unparsed game data.
        if "/license" in path:
            validset.update({"b", "p", "div"})
        if fxn_valid_tags:
            fxn_valid_tags(struct, name, path, validset)
        tags = get_unique_tag_set(text)
        assert tags.issubset(validset), f"{name} : {text} - {tags}"

    for k, v in struct.items():
        if isinstance(v, dict):
            markdown_pass(v, name, f"{path}/{k}", fxn_valid_tags)
        elif isinstance(v, list):
            for item in v:
                if isinstance(item, dict):
                    markdown_pass(item, name, f"{path}/{k}", fxn_valid_tags)
                elif isinstance(item, str) and item.find("<") > -1:
                    raise AssertionError()  # For now, I'm unaware of any tags in lists of strings
        elif isinstance(v, str) and k not in NON_PROSE_KEYS and v.find("<") > -1:
            # Strip empty divs (e.g. <div class="clear"></div>) — structural AoN artifacts
            if "<div" in v:
                bs = BeautifulSoup(v, "html.parser")
                changed = False
                for div in bs.find_all("div"):
                    if not div.contents or not div.get_text(strip=True):
                        div.decompose()
                        changed = True
                if changed:
                    v = str(bs)
                    struct[k] = v
            _validate_acceptable_tags(v, fxn_valid_tags)
            struct[k] = md(v).strip()
            log_element("markdown.log")("{} : {}".format(f"{path}/{k}", name))
        elif isinstance(v, str) and k not in NON_PROSE_KEYS:
            struct[k] = _plain(v)
