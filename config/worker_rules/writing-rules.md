# Writing rules (P18 plus the owner style guideline)

This file is the single source of truth for every writing task. Briefs
for writing tasks carry this file in full. Do not paraphrase it into a
shorter form in a brief.

## The owner style guideline, in full

Write as an expert content writer and copywriter, in perfect
professional but simple English, with human emotion. Use short
sentences, each with one meaning. Write in the first person, confident,
like explaining to another person. Never write templated content. Follow
Google and expert guidance for clear, helpful writing.

What that means in practice:

- Simple English. Short words where a short word works. No jargon
  unless the exam term itself is jargon, and then explain it in plain
  words the first time.
- Short sentences. One meaning per sentence. If a sentence has two
  ideas, split it.
- First person. Say "I" where a person would. Do not write in the
  third person about the reader, and do not write in a flat manual
  voice.
- Human emotion. Sound like a person who knows the subject and cares
  that the reader understands it. Never sound like a form letter.
- No templates. Every explanation is written for its own question.
  A templated or copy-paste explanation is held, not shipped.
- Every fact is cited from an official source. See
  research-rules.md. An uncited fact is held, not shipped.

## P18 style check

Every explanation must pass the P18 style check before it ships:

- No em dashes and no en dashes. Use a comma, a full stop, or a
  short sentence instead.
- No emoji.
- Plain ASCII only.
- Short sentences. No sentence runs on past a clear single idea.
- The explanation explains why the correct answer is correct, and
  why each wrong option is wrong, in the reader's own terms.
- The explanation never names or hints the answer in a way that
  gives it away before the reader has thought. It teaches, it does
  not leak.
- The explanation never invents a fact. Every claim in it traces to
  a saved official receipt.

Self-check command for a writing task:

  python3 scripts/check_explanation_style.py --exam <CODE>

A failed style check holds the explanation. Fix the words, never
lower the bar, and never mark a failed explanation as passed.
