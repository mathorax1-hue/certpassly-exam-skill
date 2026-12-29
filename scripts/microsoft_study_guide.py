"""Strict, semantic Microsoft Learn study-guide parser.

Only the documented English study-guide HTML shape is admitted. Summary and
details must agree exactly; objectives are whole HTML list items, never raw
physical lines. Unrecognized or future-effective forms fail closed.
"""
from datetime import date, datetime, timezone
from html.parser import HTMLParser
import re

MAX_OBJECTIVES = 128
MAX_DOMAINS = 32
HEADINGS = {f"h{i}" for i in range(1, 7)}
HIDDEN = {"script", "style", "head", "template", "svg", "noscript"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

# PL-300's English scope effective April 20, 2026 has one publisher heading
# level anomaly: the second weighted domain and its groups are H4 siblings.
# Admit only that observed full profile, not arbitrary weighted subheadings.
PL300_MIXED_EFFECTIVE = date(2026, 4, 20)
PL300_MIXED_TITLE = "Microsoft Power BI Data Analyst"
PL300_MIXED_PROFILE = (
    ("Prepare the data", 25, 30, True),
    ("Model the data", 25, 30, True),
    ("Visualize and analyze the data", 25, 30, True),
    ("Manage and secure Power BI", 15, 20, True),
)
PL300_MIXED_TAGS = ("h3", "h4", "h3", "h3")
# These are the observed list-item and subgroup counts, not inferred weights.
PL300_MIXED_COVERAGE = ((17, 3), (16, 3), (30, 3), (15, 2))



def clean(text):
    return " ".join(text.split())


class Blocks(HTMLParser):
    """Keep semantic heading/list/paragraph blocks, including wrapped text."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lang = None
        self.hidden = []
        self.current = None
        self.blocks = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "html":
            self.lang = attrs.get("lang")
        if (self.hidden or tag in HIDDEN or "hidden" in attrs
                or (attrs.get("aria-hidden") or "").casefold() == "true"):
            if tag not in VOID:
                self.hidden.append(tag)
            return
        if self.current is not None:
            if tag == "li" or tag in HEADINGS:
                # Nested lists/headings are outside the observed layout.
                self.current[2] = True
            if tag == "br":
                self.current[1].append(" ")
            return
        if tag in HEADINGS or tag in {"li", "p"}:
            self.current = [tag, [], False]

    def handle_endtag(self, tag):
        if self.hidden:
            if tag in self.hidden:
                while self.hidden:
                    if self.hidden.pop() == tag:
                        break
            return
        if self.current is None:
            return
        if tag == self.current[0]:
            kind, chunks, ambiguous = self.current
            text = clean("".join(chunks))
            if text:
                self.blocks.append((kind if not ambiguous else "ambiguous", text))
            self.current = None

    def handle_data(self, data):
        if self.hidden:
            return
        if self.current is not None:
            self.current[1].append(data)
        elif clean(data):
            # Unexpected visible prose within a detail section must not be
            # silently dropped just because its container is unfamiliar.
            self.blocks.append(("raw", clean(data)))


def _day(value):
    if value is None:
        return datetime.now(timezone.utc).date()
    return value.date() if isinstance(value, datetime) else value


def _head_identity(h1):
    return re.fullmatch(r"Study guide for Exam ([A-Z][A-Z0-9-]+): (.+)", h1, re.I)


def _weighted_heading(text):
    # Microsoft publishes weights inside a final parenthetical expression.
    # Generic domain_line's separator alternative can misread 25–30% as
    # a name ending in "(25" followed by exact 30%; never use that grammar.
    import vendor_syllabus as vs
    m = re.fullmatch(rf"(?P<name>[^()]+?)\s+\(\s*{vs.WEIGHT}\s*\)", text, re.I)
    if not m:
        return None
    name = clean(m.group("name"))
    lo = vs.number(m.group("lo"))
    upper = m.group("hi")
    hi = vs.number(upper) if upper is not None else lo
    if not 2 <= len(name) <= 140 or not 0 <= lo <= hi <= 100:
        raise ValueError("Microsoft study guide invalid domain weight")
    return name, lo, hi, upper is not None


def parse(blob, vendor, title=None, code=None, current=None, captured_at=None, required=False):
    """Return None for unrelated documents; never fall back for guide-shaped HTML."""
    if vendor != "microsoft":
        return None
    import vendor_syllabus as vs

    parser = Blocks()
    parser.feed(blob.decode("utf-8-sig"))
    parser.close()
    blocks = parser.blocks
    h1s = [t for kind, t in blocks if kind == "h1"]
    guides = [h for h in h1s if _head_identity(h)]
    summaries = [i for i, (kind, t) in enumerate(blocks)
                 if kind == "h3" and t.casefold() == "skills at a glance"]
    scopes = [i for i, (kind, t) in enumerate(blocks)
              if kind == "h2" and re.match(r"Skills measured\b", t, re.I)]
    # Keep existing simple Microsoft exam-outline formats. A recognizable
    # Learn study guide, however, must not fall back to the flat parser.
    if not required and not guides and not summaries and not any(
            re.match(r"Skills measured as of\b", blocks[i][1], re.I) for i in scopes):
        return None
    if len(h1s) != 1 or len(guides) != 1:
        raise ValueError("Microsoft study guide title is missing or ambiguous")
    if (parser.lang or "").casefold() not in {"en", "en-us"}:
        raise ValueError("Microsoft study guide English language not established")
    identity = _head_identity(guides[0])
    if title is not None and clean(title).casefold() not in {
            clean(guides[0]).casefold(), clean(identity[2]).casefold()}:
        raise ValueError("Microsoft study guide title mismatch")
    if code is not None and clean(code).casefold() != identity[1].casefold():
        raise ValueError("Microsoft study guide code mismatch")
    if len(scopes) != 1:
        raise ValueError("Microsoft study guide effective scope missing or ambiguous")
    start = scopes[0]
    date_match = re.fullmatch(r"Skills measured as of (.+)", blocks[start][1], re.I)
    if not date_match:
        raise ValueError("Microsoft study guide effective date missing")
    try:
        effective = vs.parse_date(date_match[1])
    except ValueError as exc:
        raise ValueError("Microsoft study guide effective date unreadable") from exc
    if effective > min(_day(current), _day(captured_at)):
        raise ValueError("Microsoft study guide scope is future-effective")
    ends = [i for i in range(start + 1, len(blocks)) if blocks[i][0] == "h2"]
    if not ends or blocks[ends[0]][1].casefold() != "study resources":
        raise ValueError("Microsoft study guide detailed scope boundary missing")
    end = ends[0]
    if len(summaries) != 1 or not start < summaries[0] < end:
        raise ValueError("Microsoft study guide summary missing or ambiguous")
    summary = summaries[0]
    reference = []
    idx = summary + 1
    while idx < end and blocks[idx][0] == "li":
        parsed = _weighted_heading(blocks[idx][1])
        if parsed is None:
            raise ValueError("Microsoft study guide unweighted summary row")
        reference.append(parsed)
        if len(reference) > MAX_DOMAINS:
            raise ValueError("Microsoft study guide domain limit exceeded")
        idx += 1
    if not reference:
        raise ValueError("Microsoft study guide summary has no domains")
    if len({t[0].casefold() for t in reference}) != len(reference):
        raise ValueError("Microsoft study guide duplicate summary domains")

    # Unchanged guides continue through the original H3/H4 parser. A
    # weighted H4 is a domain boundary only for the exact reviewed identity,
    # effective date, summary, ordered tag pattern, and coverage profile.
    pl300_identity = (identity[1].casefold() == "pl-300"
                      and clean(identity[2]).casefold() == PL300_MIXED_TITLE.casefold())
    mixed = pl300_identity and any(
        kind == "h4" and _weighted_heading(text) is not None
        for kind, text in blocks[idx:end]
    )
    if mixed and (effective != PL300_MIXED_EFFECTIVE
                  or tuple(reference) != PL300_MIXED_PROFILE):
        raise ValueError("Microsoft PL-300 mixed heading profile mismatch")

    details = []
    rows = []
    current_row = None
    group_pending = False
    mixed_tags = []
    mixed_counts = []
    for kind, text in blocks[idx:end]:
        weighted_h4 = mixed and kind == "h4" and _weighted_heading(text) is not None
        if kind == "h3" or weighted_h4:
            if current_row is not None and (not current_row["objectives"] or group_pending):
                raise ValueError("Microsoft study guide detailed objective list incomplete")
            parsed = _weighted_heading(text)
            if parsed is None:
                raise ValueError("Microsoft study guide unweighted detailed domain")
            details.append(parsed)
            if mixed:
                mixed_tags.append(kind)
                mixed_counts.append([0, 0])
            current_row = vs.make_domain(len(rows) + 1, *parsed, text)
            rows.append(current_row)
            if len(rows) > MAX_DOMAINS:
                raise ValueError("Microsoft study guide domain limit exceeded")
            group_pending = False
        elif kind in {"h4", "li"} and current_row is not None:
            if kind == "h4":
                if group_pending:
                    raise ValueError("Microsoft study guide empty objective group")
                group_pending = True
                if mixed:
                    mixed_counts[-1][1] += 1
            else:
                if mixed:
                    if mixed_counts[-1][1] == 0:
                        raise ValueError("Microsoft PL-300 mixed heading objective group missing")
                    mixed_counts[-1][0] += 1
                group_pending = False
            if len(current_row["objectives"]) >= MAX_OBJECTIVES:
                raise ValueError("Microsoft study guide objective limit exceeded")
            current_row["objectives"].append(text)
        else:
            raise ValueError("Microsoft study guide unrecognized detailed objective block")
    if not rows or not current_row["objectives"] or group_pending:
        raise ValueError("Microsoft study guide detailed objective list incomplete")
    if len({t[0].casefold() for t in details}) != len(details):
        raise ValueError("Microsoft study guide duplicate detailed domains")
    if reference != details:
        raise ValueError("Microsoft study guide summary/detail domains or weights differ")
    if mixed and (tuple(mixed_tags) != PL300_MIXED_TAGS
                  or tuple(map(tuple, mixed_counts)) != PL300_MIXED_COVERAGE):
        raise ValueError("Microsoft PL-300 mixed heading objective coverage or order mismatch")
    return vs.validate_domains(rows)
