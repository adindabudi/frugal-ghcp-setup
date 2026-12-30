---
name: review-change
description: Write the review this chat holds to docs/review.md, checked by review.py.
disable-model-invocation: true
---

# Record the review

Run `python3 <folder of the review-change skill>/review.py new --base <base>` and copy every bug the review in this chat
listed into `docs/review.md`, one finding each, with its file and line; a bug nobody reproduced is Medium. Do not
drop or merge bugs. Run `review.py check` until it passes. Reply with the verdict and one line per finding.

On Windows, use `py -3` (or `python`) where a command here says `python3`.
