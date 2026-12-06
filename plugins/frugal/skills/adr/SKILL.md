---
name: adr
description: Record the decisions that are expensive to undo (language or framework, data storage, authentication, hosting, external services, public APIs) as short ADRs in docs/adr/, each with at least two options and what undoing it would cost, checked by adr.py check. Use after /prd-author or before a build, when such a choice is open or the user wants one written down.
disable-model-invocation: true
---

# Architecture decisions

Goal: every choice that would take days to undo once code depends on it is made once, on purpose, and written where the build and every later chat read it. Input: the PRD (`docs/PRD.md`) and `docs/adr/`. Output: `docs/adr/NNNN-<slug>.md`. Done when `python3 <folder of the adr skill>/adr.py check` exits 0 and the user has seen each decision. On Windows, use `py -3` (or `python`) where a command here says `python3`.

The `skill` tool does not list this skill (it is hidden from the model on purpose), so after a compaction read this file again with `view` (`<folder of the adr skill>/SKILL.md`).

What deserves an ADR: the language or framework; how data is stored, and its shape once it holds user data; authentication when users sign in, also when the PRD names the sign-in method: how they sign in, where sessions live and when they end, how passwords are stored (changing these later logs everyone out or forces password resets); hosting and deployment; an external service; a public API or file format that others will depend on. Not names, folder layout, or a library you can swap in an hour, and not what the PRD already fixes: that is a requirement, not a decision. A choice that only follows from another one, such as the chosen database's driver or a protocol server in the chosen framework's process, goes in that ADR's Decision and Consequences, not in an ADR of its own, even when the PRD lists it as a decision: it is undone with its parent, never alone. Most small tools need none, and that is a fine answer.

1. **Read.** Run `python3 <folder of the prd-to-release skill>/trace.py init` and `python3 <folder of the adr skill>/adr.py list` in one request. Read a requirement in full with `trace.py show <ID>` when its line is cut. List the open decisions that deserve an ADR, each with the requirement IDs that force it. If there are none, say so in one line with the reason, and stop.
2. **Ask once.** A decision the PRD or the user already made needs no question: record it as `accepted`. A product the PRD names by a name that can mean more than one (`azure local`: Azure Local on the customer's own servers, or Azurite and the Cosmos DB Emulator on a developer's machine) is not decided yet: give each product it can mean as an option, by its exact name, and recommend the one the PRD's context points to. For each other one, put in one message 2 or 3 real options, each with what it would cost to undo later and what it means for the requirements that force it, and your recommendation: the simplest option that meets those requirements, with nothing added for needs nobody stated. For storing passwords, recommend the hashing function the chosen language already ships, such as `crypto.scrypt` in Node or `hashlib.scrypt` in Python, over a package, and name it in the ADR: there is nothing to install, pin or keep up to date. Then end your turn. If the user says to go on, your recommendations are accepted; say so in the Decision section.
3. **Write.** For each decision run `python3 <folder of the adr skill>/adr.py new "<title in the user's language>"`: it writes the next numbered file from the template and prints what `check` requires, so there is no need to read `adr.py`. Replace every `<...>` in the user's language, keeping the field names, the status words and the section headings of the template:
   - `Status:` `accepted`, or `proposed` while the user has not decided; `Requirements:` the PRD IDs it serves;
   - Context: what forces it, in a few lines, with the IDs;
   - Options: at least two, the chosen one included, each with `Undo cost:`;
   - Decision: the choice and why, in one paragraph;
   - Consequences: what gets easier, what gets harder, what the build must now do;
   - Confirmation: how a test or a script shows the build follows it (`no ORM package in the lock file`, `every route test calls /api/v1/...`).

   To replace an earlier decision, write a new ADR and set the old one's status to `superseded by NNNN`; do not rewrite the old decision.
4. **Gate.** Run `python3 <folder of the adr skill>/adr.py check`. It exits 1 and names each file with what is missing or wrong. Fix only that and run it again: three runs at most. What still fails goes in the report, not into a guess.
5. **Report and hand off.** One line per ADR (number, title, status), the decisions still `proposed`, and what `check` says. Next, in a new chat: `/prd-to-release Build <app> from docs/PRD.md.`, which reads the accepted ADRs before its tests. The build makes hundreds of requests, and each re-sends the whole chat; the files carry what this chat settled.
