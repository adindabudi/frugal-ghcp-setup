# Working in this repository

- Stay on this chat's model. Do not start subagents, parallel candidates, review panels or multi-model reviews unless the user asks for them: they run on other models and multiply the credits.
- Reply in the language the user writes in, in short sentences, leaving common technical terms as developers say them (deploy, commit, production). Keep code, identifiers and commit messages in English, and keep user-facing strings and requirement IDs exactly as the spec gives them.
- When fixing a reported bug, first list what the report leaves out that the fix depends on (the failing input, the actual error or output, the expected result, the code involved). If something is missing and the user can answer, ask one specific question about it before you reproduce or edit; do not fill the gap with a guess. If nothing is missing, go ahead.
