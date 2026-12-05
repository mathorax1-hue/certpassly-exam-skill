#!/usr/bin/env python3
"""Review page renderer (step 8b Phase 2).

Reads a review pack (review/<run>/items/*.json plus
manifest.json) and writes one self-contained
review/<run>/index.html. No external scripts, fonts or URLs.
The page works on a phone and offline: image on the left,
text on the right (stacked on a narrow screen), clickable
answers, an edit box for corrections, and a button that
downloads review/<run>/answers.json. Each held item shows
the full stem and options, the stored key, the proposed key
when one exists, and the official source quote with its
receipt id and sha256, or marks the field missing.

The OCR best guess is labelled on the page as a guess. It
never becomes a key on its own.

Confirm items (ORDER-013 option D, queue "confirm") get their
own section: the researched key with one value per row, the
source shown as plain text without the scheme, the exact quote,
clickable Yes and No, and a box for a corrected key in the same
form as shown. The page still has no external URL: the source
is text, never a link, and the full URL stays in the pack item
file.

Duplicate items (ORDER-021 X6, queue "duplicate") get a short
note only: the duplicate target, that no action is needed, and
that no fidelity row exists for the question. They carry no
stem, options or key, and no answer controls, so nobody can
answer a question that is only a marker for a held duplicate.

When the pack holds more than 50 items, the page is split
into sections by question kind (the hold reason), with a
navigation list at the top.

Two ways answers come back (see docs/REVIEW-PACK.md):
  1. Main path: Exam shows the owner queue items in chat, one
     at a time, as an image plus a click card, and writes
     review/<run>/answers.json from the owner's clicks.
  2. Phone and offline view: the owner opens this page, answers
     here, and downloads answers.json.

Usage:
  python scripts/render_review_page.py --pack-dir review/<run>
    [--out review/<run>/index.html] [--page-size 50]
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

PAGE_SIZE_DEFAULT = 50

# The question kinds, in the order they appear on the page.
KIND_ORDER = ["text_right", "which_answer", "type_it", "file_name_right",
              "confirm_researched_key", "duplicate_of"]


def _esc(value):
    return html.escape(str(value or ""), quote=True)


def _show_url(url):
    """A source URL as plain text, without the scheme.

    The page must stay self-contained with no external URL, so the
    source is shown as host and path, never as a link and never
    with a scheme. The full URL is in the pack item file.
    """
    text = str(url or "").strip()
    for scheme in ("https://", "http://"):
        if text.lower().startswith(scheme):
            text = text[len(scheme):]
            break
    return text


def _load_items(pack_dir):
    pack_dir = Path(pack_dir)
    items = []
    items_dir = pack_dir / "items"
    if items_dir.is_dir():
        for path in sorted(items_dir.glob("*.json")):
            try:
                with open(path, encoding="utf-8") as fh:
                    items.append(json.load(fh))
            except Exception:
                continue
    manifest = {}
    manifest_path = pack_dir / "manifest.json"
    if manifest_path.is_file():
        try:
            with open(manifest_path, encoding="utf-8") as fh:
                manifest = json.load(fh)
        except Exception:
            manifest = {}
    return items, manifest


def _group_items(items, page_size):
    """Group items by question kind when the pack is large.

    Returns a list of (title, items) groups. Small packs get
    one group. Large packs get one group per question kind.
    """
    if len(items) <= page_size:
        return [("All items", items)]
    groups = []
    for kind in KIND_ORDER:
        part = [i for i in items if i.get("question_kind") == kind]
        if part:
            groups.append((kind, part))
    rest = [i for i in items if i.get("question_kind") not in KIND_ORDER]
    if rest:
        groups.append(("other", rest))
    return groups


def _item_html(item):
    qid = _esc(item.get("qid"))
    question = _esc(item.get("question"))
    stem = _esc(item.get("stem"))
    options = item.get("options") or {}
    marked = _esc(item.get("marked_answer"))
    reasons = "; ".join(item.get("hold_reasons") or [])
    ocr_guess = item.get("ocr_best_guess")
    images = item.get("image_paths") or []
    kind = item.get("question_kind") or ""
    queue = _esc(item.get("queue"))
    parts = []
    parts.append('<article class="item" id="%s">' % qid)
    parts.append('<h3>%s <span class="queue">%s</span></h3>' % (qid, queue))
    if kind == "confirm_researched_key":
        parts.append('<p class="reasons">Researched key, not '
                     'owner-confirmed.</p>')
    elif kind == "duplicate_of":
        parts.append('<p class="reasons">Held: %s</p>' % _esc(reasons))
        parts.append('<p class="question">%s</p>' % question)
        parts.append('<p class="duplicate">Duplicate of %s (%s). '
                     'No action needed. This item stays held. No '
                     'fidelity row exists for this question in this '
                     'run, so the pack claims no key, stem or '
                     'options for it.</p>'
                     % (_esc(item.get("duplicate_of")),
                        _esc(item.get("duplicate_kind"))))
        parts.append('</article>')
        return "\n".join(parts)
    else:
        parts.append('<p class="reasons">Held: %s</p>' % _esc(reasons))
    parts.append('<div class="cols">')
    parts.append('<div class="images">')
    if images:
        for rel in images:
            parts.append('<img src="%s" alt="page image for %s">'
                         % (_esc(rel), qid))
    else:
        parts.append('<p class="noimg">No page image in the pack.</p>')
    parts.append('</div>')
    parts.append('<div class="text">')
    parts.append('<p class="question">%s</p>' % question)
    if stem:
        parts.append('<p class="stem">%s</p>' % stem)
    if kind == "confirm_researched_key":
        parts.append(_confirm_html(item))
    else:
        parts.append(_held_keys_html(item))
    if marked:
        parts.append('<p class="marked">Marked answer: %s</p>' % marked)
    if options:
        parts.append('<div class="options">')
        for letter in sorted(options):
            parts.append(
                '<label><input type="radio" name="ans-%s" value="%s"> '
                '<b>%s.</b> %s</label><br>'
                % (qid, _esc(letter), _esc(letter.upper()),
                   _esc(options[letter])))
        parts.append('</div>')
    if kind in ("text_right", "file_name_right"):
        parts.append(
            '<p><label><input type="radio" name="ans-%s" value="yes"> '
            'Yes, this is right</label><br>'
            '<label><input type="radio" name="ans-%s" value="no"> '
            'No, it needs a fix</label></p>' % (qid, qid))
    if kind == "confirm_researched_key":
        parts.append(
            '<p><label><input type="radio" name="ans-%s" value="yes"> '
            'Yes, this key is right</label><br>'
            '<label><input type="radio" name="ans-%s" value="no"> '
            'No, this key is wrong</label></p>' % (qid, qid))
        parts.append(
            '<label>Corrected key (same form as shown, one value per '
            'row, comma-separated):<br>'
            '<input type="text" name="corrected-%s" '
            'placeholder="yes, no"></label>' % qid)
    if ocr_guess:
        parts.append(
            '<p class="guess">OCR guess (not verified, never a key): '
            '%s</p>' % _esc(ocr_guess))
    if kind != "confirm_researched_key":
        parts.append('<label>Correction or note:<br>'
                     '<textarea name="note-%s" rows="2"></textarea></label>'
                     % qid)
    parts.append('</div></div></article>')
    return "\n".join(parts)


def _ai_suggestion_html(item):
    """The AI suggestion, next to the stored key (ORDER-022 Z7).

    One paragraph in this form: "AI suggests BE, 97 percent
    confidence, because Band 90 to 97 (...). No deductions.",
    then one line per option: letter, verdict, reason, receipt
    id or "no receipt". All plain text, escaped, never a link.
    An item with no ai_suggestion field shows nothing here: no
    guess, no placeholder percentage. The suggestion is advice
    next to the stored key, never a pre-selected answer: the
    pick-one card below still offers the stored key and the
    proposed key, and answering from the page still writes only
    the owner decision into answers.json.
    """
    suggestion = item.get("ai_suggestion")
    if not isinstance(suggestion, dict):
        return ""
    parts = []
    key = suggestion.get("suggested_key")
    pct = suggestion.get("confidence_pct")
    basis = suggestion.get("confidence_basis")
    if key and pct is not None and basis:
        parts.append('<p class="suggestion">AI suggests <b>%s</b>, '
                     '%s percent confidence, because %s</p>'
                     % (_esc(str(key)), _esc(str(pct)), _esc(str(basis))))
    options = suggestion.get("per_option") or []
    if isinstance(options, list) and options:
        parts.append('<ul class="suggestion-options">')
        for option in options:
            if not isinstance(option, dict):
                continue
            receipt = option.get("receipt_id") or "no receipt"
            parts.append('<li><b>%s</b> %s: %s (%s)</li>'
                         % (_esc(str(option.get("letter") or "")),
                            _esc(str(option.get("verdict") or "")),
                            _esc(str(option.get("reason") or "")),
                            _esc(str(receipt))))
        parts.append('</ul>')
    return "\n".join(parts)


def _held_keys_html(item):
    """The stored key, the proposed key and the source for a held item.

    The stored key is the marked answer from the split. The proposed
    key, when present, is a researched key, not owner-confirmed. The
    source URL is shown as plain text without the scheme, so the
    page keeps no external URL. A missing field is shown as missing,
    never filled by guessing.
    """
    parts = []
    stored = item.get("stored_key") or item.get("marked_answer")
    if stored:
        parts.append('<p class="stored">Stored key: <b>%s</b></p>'
                     % _esc(str(stored)))
    else:
        parts.append('<p class="missing">Stored key: missing from '
                     'the pack.</p>')
    proposed = item.get("proposed_key")
    if isinstance(proposed, list) and proposed:
        parts.append('<p class="proposed">Proposed key (researched, '
                     'not owner-confirmed): <b>%s</b></p>'
                     % _esc(", ".join(str(v) for v in proposed)))
    parts.append(_ai_suggestion_html(item))
    parts.append(_source_html(item))
    return "\n".join(parts)


def _source_html(item):
    """The official source quote and receipt for one item.

    Shared by held and confirm items. A missing field is shown as
    missing, never filled by guessing.
    """
    parts = []
    source_url = item.get("source_url")
    quote = item.get("quote")
    receipt_id = item.get("receipt_id")
    receipt_sha = item.get("receipt_sha256")
    if source_url:
        parts.append('<p class="source">Source: %s</p>'
                     % _esc(_show_url(source_url)))
    else:
        parts.append('<p class="missing">Source: missing from the pack.</p>')
    if quote:
        parts.append('<p class="quote">Quote: %s</p>' % _esc(quote))
    else:
        parts.append('<p class="missing">Quote: missing from the pack.</p>')
    if receipt_id:
        parts.append('<p class="receipt">Receipt: %s</p>'
                     % _esc(receipt_id))
    else:
        parts.append('<p class="missing">Receipt: missing from the pack.</p>')
    if receipt_sha:
        parts.append('<p class="receipt">Receipt sha256: %s</p>'
                     % _esc(receipt_sha))
    else:
        parts.append('<p class="missing">Receipt sha256: missing from '
                     'the pack.</p>')
    return "\n".join(parts)


def _confirm_html(item):
    """The researched key, source and quote for a confirm item.

    The source URL is shown as plain text without the scheme, so
    the page keeps no external URL. A missing field is shown as
    missing, never filled by guessing.
    """
    parts = []
    key = item.get("researched_key")
    rows = item.get("key_rows") or []
    if isinstance(key, list) and key:
        parts.append('<div class="key"><p>Researched key:</p><ul>')
        for i, val in enumerate(key):
            row = rows[i] if i < len(rows) else {}
            label = _esc(row.get("text") or row.get("id") or ("row %d" % (i + 1)))
            parts.append('<li>%s: <b>%s</b></li>'
                         % (label, _esc(str(val))))
        parts.append('</ul></div>')
    else:
        parts.append('<p class="missing">Researched key: missing from '
                     'the pack.</p>')
    parts.append(_ai_suggestion_html(item))
    parts.append(_source_html(item))
    confidence = item.get("confidence")
    if confidence:
        parts.append('<p class="confidence">Confidence: %s</p>'
                     % _esc(confidence))
    for field in (item.get("missing_fields") or []):
        if field not in ("researched_key", "source_url", "quote",
                         "receipt_id", "receipt_sha256"):
            parts.append('<p class="missing">%s: missing from the pack.</p>'
                         % _esc(field))
    return "\n".join(parts)


def render_page(pack_dir, out_path, page_size=PAGE_SIZE_DEFAULT):
    """Render the page. Returns (item count, group count)."""
    pack_dir = Path(pack_dir)
    items, manifest = _load_items(pack_dir)
    exam = _esc(manifest.get("exam") or "")
    run = _esc(manifest.get("run") or "")
    groups = _group_items(items, page_size)
    lines = []
    lines.append('<!DOCTYPE html>')
    lines.append('<html lang="en"><head><meta charset="utf-8">')
    lines.append('<meta name="viewport" '
                 'content="width=device-width, initial-scale=1">')
    lines.append('<title>Review pack %s %s</title>' % (exam, run))
    lines.append('<style>')
    lines.append('body{font-family:system-ui,sans-serif;margin:1em;'
                 'max-width:1100px}')
    lines.append('.cols{display:flex;gap:1em}')
    lines.append('.images{flex:1 1 50%} .text{flex:1 1 50%}')
    lines.append('img{max-width:100%;height:auto;display:block;'
                 'margin-bottom:.5em}')
    lines.append('textarea{width:100%}')
    lines.append('.guess{color:#555;font-style:italic}')
    lines.append('.reasons{color:#555;font-size:.9em}')
    lines.append('.queue{font-size:.8em;color:#555}')
    lines.append('@media (max-width:700px){.cols{flex-direction:column}}')
    lines.append('</style></head><body>')
    lines.append('<h1>Review pack %s, run %s</h1>' % (exam, run))
    confirm_count = sum(1 for i in items
                        if i.get("question_kind")
                        == "confirm_researched_key")
    held_count = len(items) - confirm_count
    if confirm_count:
        lines.append('<p>%d held items and %d to confirm. Answer each '
                     'one, then download answers.json at the bottom.</p>'
                     % (held_count, confirm_count))
    else:
        lines.append('<p>%d held items. Answer each one, then download '
                     'answers.json at the bottom.</p>' % len(items))
    if len(groups) > 1:
        lines.append('<nav><p>Sections:</p><ul>')
        for title, part in groups:
            anchor = "sec-" + _esc(title).replace("_", "-")
            lines.append('<li><a href="#%s">%s (%d)</a></li>'
                         % (anchor, _esc(title), len(part)))
        lines.append('</ul></nav>')
    for title, part in groups:
        anchor = "sec-" + _esc(title).replace("_", "-")
        if len(groups) > 1:
            lines.append('<section id="%s"><h2>%s</h2>' % (anchor, _esc(title)))
        for item in part:
            lines.append(_item_html(item))
        if len(groups) > 1:
            lines.append('</section>')
    lines.append('<p><button id="dl">Download answers.json</button></p>')
    lines.append('<script>')
    lines.append('document.getElementById("dl").addEventListener'
                 '("click", function(){')
    lines.append('var out={exam:%s, run:%s, answers:[]};'
                 % (json.dumps(manifest.get("exam")),
                    json.dumps(manifest.get("run"))))
    lines.append('document.querySelectorAll("article.item").forEach'
                 '(function(a){')
    lines.append('var qid=a.id;')
    lines.append('var sel=a.querySelector('
                 '"input[name=\\"ans-"+qid+\\"]:checked");')
    lines.append('var note=a.querySelector('
                 '"textarea[name=\\"note-"+qid+\\"]");')
    lines.append('var corr=a.querySelector('
                 '"input[name=\\"corrected-"+qid+\\"]");')
    lines.append('var entry={qid:qid,'
                 ' answer: sel ? sel.value : null,'
                 ' note: note ? note.value : ""};')
    lines.append('if(corr && corr.value.trim()){')
    lines.append('entry.corrected_key=corr.value.split(",").map('
                 'function(s){return s.trim().toLowerCase();}).filter('
                 'function(s){return s;});}')
    lines.append('out.answers.push(entry);});')
    lines.append('var blob=new Blob([JSON.stringify(out,null,1)],'
                 '{type:"application/json"});')
    lines.append('var a=document.createElement("a");')
    lines.append('a.href=URL.createObjectURL(blob);')
    lines.append('a.download="answers.json"; a.click();});')
    lines.append('</script></body></html>')
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(items), len(groups)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pack-dir", required=True,
                    help="Review pack directory (holds items/ and manifest.json)")
    ap.add_argument("--out", default=None,
                    help="Output HTML path (default <pack-dir>/index.html)")
    ap.add_argument("--page-size", type=int, default=PAGE_SIZE_DEFAULT)
    args = ap.parse_args(argv)
    out = args.out or str(Path(args.pack_dir) / "index.html")
    count, groups = render_page(args.pack_dir, out, args.page_size)
    print(json.dumps({"items": count, "groups": groups, "out": out}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
