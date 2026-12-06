# PRD: <product or feature name>

## Goal

<1-3 sentences: the problem, for whom, and how the user will know it works (a number where there is one).>

## Functional requirements

One line per requirement, starting with its ID. Each has at least one example a test can check (input -> output, a value, or the exact message).

- **FR-1** <What the system does>. Example: <input> -> <expected output>.
- **FR-2** <...>. Example: when <condition>, the page shows "<exact text>".
- **FR-3** <Screen ...> as in Figma (<frame link, node 12:3>). Empty state: "<text>". Error state: "<text>".

## Non-functional requirements

Numbers, not adjectives.

- **NFR-1** <Operation X> finishes in under <200 ms> for <1,000 rows>.
- **NFR-2** <Size limits, number of users, runtime version, supported browsers>.

## Documentation

- **FR-20** <Which document, for whom, in which language>. Example: `README.md` has the install steps and a quick start; an admin guide in `docs/admin.md`, in the admins' language.

## Machine prerequisites

- <Services or emulators the app needs, certificates to trust, anything that needs admin rights. `None` if there are none.>

## Done when

- Every example above passes through the `Test command`, run by the agent, and the result is named in its final reply.
- The automated tests are committed, so the next change can be checked again.
- What could not be tested is named, with why. It is not done.
- If the environment (tools, permissions, network) blocks a test, fix it first, or report it as a blocker with its exact error.

## Out of scope

- <A feature that must not be built in this release.>
- <An integration that is not needed yet.>

## Terms

- <Domain term>: <short meaning>.

## Assumptions

- <A recommended answer the user has not confirmed, with the ID at the end (FR-3).>

## Open questions

- <What is not decided yet. The agent asks about it first instead of guessing.>
