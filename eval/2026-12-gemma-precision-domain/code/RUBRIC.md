# Blind translation grading

Each item in your packet (after `###`, its key) is a passage of formal speech from one organisation (prepared
talks, set questions and set texts), with:
- SOURCE: the text the translator was given;
- REFERENCE: the organisation's official published text in the target language;
- several candidate translations under letters (A, B, ...). Their order and letters mean nothing; judge each on its own
  against the SOURCE's meaning, using the REFERENCE as the model of correct wording.

Score each candidate:
- adequacy (1-5): how much of the meaning it carries. 5 = all of it (wording may differ); 4 = a small nuance lost or
  slightly off; 3 = a secondary part lost or wrong, the main point kept; 2 = a main part lost or wrong; 1 = little or
  nothing of the meaning, empty, or not in the target language.
- fluency (1-5): how natural and grammatical it is in the target language, whatever its meaning.
- major (true/false): meaning changed (a wrong fact, number, name or negation), a substantive omission, added content
  not in the source, the wrong language or script, or no translation.
- term (true/false): true when it gets one of the organisation's established terms, titles or names, or the wording
  of a text it quotes, wrong: a word the organisation does not use for it in that language. Compare with the
  REFERENCE's terms.

Be strict and consistent: a translation that is fluent but drops a clause is not a 5.

Output: one JSON object per line (JSONL), one line per item, in packet order, nothing else:
{"key": "<the item key after ###>", "A": {"adequacy": n, "fluency": n, "major": bool, "term": bool}, "B": {...}, ...}
