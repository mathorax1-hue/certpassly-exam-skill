# Question types read from a PDF

The technical phase (PDF to site v2, no AI by default) builds a question only
when exactly one type fits, every word is accounted for, and the answer comes
from the PDF. Anything else is held with a reason. The upstream code is in certpassly-exam-pipeline v1.3.1 (`c8d4400598c225c6a32f029f28ca24429649edd6`).

Site truth (skill 0.2.21, site commit 04ff67b84, docs/plan/SITE-TYPES-AND-SIMULATOR.md in raw-exam): 32 types, 28 publishable, 1 enabled but not publishable (long_answer), 3 held delivery modes (sectioned_delivery, unscored_pretest, adaptive_delivery). The registry and the sync check are in `scripts/check_site_sync.py`; run it to verify the copy matches the site.

## How each type is found

| Type | What the PDF must show | Answer key from |
|---|---|---|
| single_choice, multiple_select, true_false | lettered options, answer letters | answer line |
| image_based_choice | lettered options and an exhibit image | answer line |
| scenario_standalone | stem starts with `Scenario:`, one answer letter | answer line |
| case_study_group | `Case Study: <title>` text, one question with a scenario above it | answer line |
| yes_no_matrix | answer area with Yes and No columns, one control per row | 2 pixel methods agree |
| single_choice_matrix | grid of radios with a unique text header over each column | 2 pixel methods agree |
| multi_select_matrix | grid of controls; at least one row has more than one marked column, or the stem says you may select more than one column | 2 pixel methods agree; key is `{row: [columns]}` |
| inline_dropdown, multi_blank_dropdown | drop-down lists in the answer area, sentence text around them | 2 pixel methods agree |
| hotspot_single, hotspot_multi | `HOTSPOT` stem, labelled boxes, marked box in the answer image | 2 pixel methods agree |
| active_screen | screen image with clickable regions, marked region in the answer image | 2 pixel methods agree; export with measured regions, never with only a labelled list |
| ordering | stem says order or arrange, numbered steps, answer is every step once | answer line |
| matching | stem says match, numbered items, lettered targets, pairs like `1-B` | answer line |
| categorization | stem says categorize or classify, pairs item to category | answer line |
| drag_drop | stem says drag, pairs item to slot | answer line |
| text_cloze | stem says type the missing word or fill in each blank; blanks are ______ or [blank] | answer line, one value per blank |
| short_text | stem says type a short answer; no lettered options | answer line accepted list (`{accepted, match}`) |
| numeric | stem says enter the number; no lettered options | answer line value or range, optional unit and tolerance |
| multimedia_stimulus | media (image, audio or video) above a question | the child type key |
| testlet | a shared exhibit with several questions under it, each with its own type | each member key, scored on its own |

Reviewer-graded types are publishable on the site but are never auto-built from a PDF. They need `answer.reviewer_needed` true and a rubric, and they are held for human review with reason "reviewer graded": simulation_ui, terminal_task, lab_task, code_answer, audio_response. long_answer is enabled but not publishable, and it is also reviewer graded. A stem carrying one of their markers is held before any matching rule can assign a different type.

The three held delivery modes are not question types and are never emitted as items: sectioned_delivery, unscored_pretest, adaptive_delivery. A pretest item is an ordinary item with `answer.unscored` true. Sections and adaptive delivery are set by an admin, not by the export.

## Reading rules

- The answer area is found by layout (controls, list boxes, combo boxes, labelled
  boxes). More than one layout fitting means hold.
- Marks are read by at least two pixel methods of different families. Any
  conflicting method means hold.
- UI labels such as "Answer Area" and control glyphs are removed from the OCR
  words only when the layout was read. Every other word is still checked.
- A sharper OCR set (4x, then 1x plus 2x) is tried only for an answer area or an
  exhibit that is held for reading reasons. Both passes of a set must agree and
  reach the word threshold, and every confident word of the default read must
  still be in the export, so a sharper read cannot hide a line.

## Site shapes

- matrix: `interaction.matrix.rows[{id,text}]`, `columns[{id,text}]`, key `{row: column}` (single) or `{row: [columns]}` (multi_select_matrix).
- cloze dropdowns: `interaction.cloze.segments` and `blanks[{id,options[{id,text}]}]`, key `{blank: option id}`.
- text_cloze: same cloze segments, blanks have `kind: text` and no options, key `{blank: value}`.
- short_text: `{accepted: [..], match: text|expression|number}`.
- numeric: `{value}` or `{range: [min, max]}`, optional `tolerance`, `tolerance_type`, `unit`.
- ordering: `interaction.ordering`, key is item indexes in order; the learner answers item index to 1 based position.
- matching: `interaction.matching_pairs`; the key maps item index to the target index after the site sort (unique, natural, case insensitive).
- categorization and drag_drop: items are `learner.choices`, slots are `interaction.drag_slots`, key `{item: slot}`.
- hotspot: `interaction.hotspot_regions[{id,label,shape:rect,coords}]` with normalized coords.
- active_screen: screen image in `learner.media[0]` plus `interaction.hotspot_regions`. The importer rejects an active_screen with only a labelled list, so never export one that way. Export with measured regions, or hold it.
- testlet series: every member is its own row with `type` testlet, the same `learner.content_blocks` repeated on each row, the same `interaction.testlet_group` (a name such as `CS1`), and its own `interaction.child_type`. Do not export a multi-question series as case_study_group or scenario_standalone rows; the v2 grader scores those as one single value.
- multimedia_stimulus: `learner.media` (kind image, audio or video, alt, captions) plus `interaction.child_type`.
- scenario_standalone and case_study_group: one question with a scenario above it and a plain single-choice answer. They are not series containers in v2.

## Export rules the site enforces

- The exam block in a v2 file is reference only. The importer reads only `exam.exam_code`. Duration, passing score, question count, domains and simulator settings must also go in a sidecar for admin or the catalog workbook, because the site ignores them in v2 import. Domain names in questions must equal the workbook domain names exactly.
- Difficulty uses the values easy, medium, hard or expert when we set it.
- Official vendor links in `answer.references` are rejected by the site until Ori allows the domains. Keep them in a sidecar. One bad link rejects the whole file.
- Never rely on `scoring_excluded`. The site stores it but never reads it. Keep answer_not_found items out of the published file.
- Any string with `<` followed by a letter, `!`, `/` or `?` is rejected by the importer. Hold the question with reason html_guard, never edit the text.

## Sync check

`scripts/check_site_sync.py` compares our registry and schema copy against the site truth at commit 04ff67b84. It fails when our copy drifts. Run it from the skill root:

    python3 scripts/check_site_sync.py

With the site files (Exam's box only, read only site worktree):

    python3 scripts/check_site_sync.py --site-config /path/to/site/config/question_types.php --site-schema /path/to/site/reference/site-format/v2/question.schema.json --report sync-report.json

Public Actions mode (no site files): check that our registry hash equals the hash in the last sync report:

    python3 scripts/check_site_sync.py --check-registry-hash sync-report.json

The report holds the site commit, the sha256 of config/question_types.php and of question.schema.json, and the type counts only. No site code is copied anywhere.

## Regression set

`tests/fixtures/question-types` holds a synthetic TEST ONLY PDF with one
question per type, plus expected holds. It is never promoted
(`promote_ready_exam.py` refuses `QTYPE-FIXTURE`). Run it with:

    python3 scripts/run_question_type_fixtures.py --upstream <patched upstream> [--sandbox <local import sandbox>]

`scripts/site_import_gate.php --grade-all` grades a correct and a near-miss
wrong response for every question and checks that every key points at an id
the learner sees.
