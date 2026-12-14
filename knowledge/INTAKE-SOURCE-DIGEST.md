# Bind fingerprint output to a single extracted source receipt

A run can have a valid intake receipt but no sources.json. Previously its
question index and change report could record an empty source digest.
The reader now uses a single extracted PDF's valid SHA-256 in the run's
intake receipt as a fallback, with no guessed digest if multiple PDFs or
malformed evidence are present. Existing declared source metadata keeps
precedence. No question data or historical index is rewritten by this
change. Archive verification must still independently hash the source.

Synthetic control: python -m pytest -q tests/test_question_fingerprint.py
