# Drag and drop key form

## The one form

A drag_drop or categorization answer key is a map from each item to
one slot. The skill emits one form only:

    {"item-0": "slot-0", "item-1": "slot-1"}

The item side is `item-<i>`, where `i` is the item index. The slot
side is `slot-<j>`, where `j` is the slot index. The first item to
the first slot is `{"item-0": "slot-0"}`.

## Why this form

The live 04ff main schema does not limit the key form. Its
`answer_key` is an open value
(`docs/musi/site-types/04ff67b84/question.schema.json`, line 450:
`"answer_key": {}`). The same file requires `drag_slots` items to
be plain strings (lines 358 to 363), so object slots fail there.

Patch p013
(`patches/upstream/v1.3.1-p013-string-id-keys.patch`) makes the
builder use string ids. The builder writes the key `item-<i>` to
`slot-<j>` (`text_structures.py`, line 167, in the patched vendor
tree). The fidelity check requires exactly that form: the key must
name every item once as `item-<i>` and each value must be a slot
index (`fidelity.py`, lines 624 to 627, in the patched vendor tree).

The import gate (`scripts/site_import_gate.php`) accepts that form.
Its `dragSlotIds` (lines 520 to 540) names a slot by its label
string (line 531), by `slot-<j>` (line 532), or by its numeric
index (line 533). Its `keyReferenceErrors` drag_drop and
categorization case (lines 678 to 700) accepts the item index or
`item-<i>` on the item side (lines 687 to 693) and any of the three
slot forms on the slot side (lines 694 to 698). It also requires
one key entry per item (lines 699 to 700).

Note: the gate accepts the label string and the numeric index too,
so `item-<i>` to `slot-<j>` is the one form the skill emits, not
the only form the gate accepts. It is the only form that the
builder emits, the fidelity check requires, and the gate accepts.

## What the gate rejects

A key value that is an object fails the gate. The check casts each
key value to a string (`scripts/site_import_gate.php`, line 569),
and casting an array to a string raises a warning. The gate turns
warnings into throws (lines 44 to 48), so the run fails and no
report is written. A test proves this
(`tests/test_site_import_gate.py`,
`DragDropStringSlotsPhpTests.test_object_key_value_throws`).

## What the builder does not do yet

The builder (`export_question_v2.py`, `export_item`) writes the
key and the plain string slots, but it does not write
`learner.choices` for a drag_drop item. The gate needs the tile
list as choices, so a bare builder export is still held until the
tiles are supplied. A test proves the key the builder emits is
accepted by the gate and by the schema once the tiles are present
(`tests/test_site_schema.py`,
`DragDropBuilderKeyFormTests.test_builder_key_accepted_by_gate_and_schema`).

## Site acceptance: unconfirmed

The site code is out of bounds for this work, so no claim is made
about what the site itself accepts. The form above is what the
skill emits and what its own gates accept.
