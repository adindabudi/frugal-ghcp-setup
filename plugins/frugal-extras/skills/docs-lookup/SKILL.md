---
name: docs-lookup
description: Look up current library, framework, SDK, or Microsoft/Azure documentation, at the version this project pins, before writing or changing code that depends on an API you are not sure of. Also lists the project's stack, the latest version of each dependency and its known vulnerabilities. Scripts over HTTPS instead of MCP tools.
---

# Docs lookup

Use this before you write code against an API, CLI flag, config key, or service limit you are not certain of, and whenever the project pins a version newer than you know. Training data goes stale; a wrong API costs a failed build and a fix round.

Run the scripts from the repository root, with `py -3` (or `python`) in place of `python3` on Windows. Output is capped at 6,000 characters.

| Need | Command |
| --- | --- |
| Docs for a library at the version this project pins | `python3 <folder of the docs-lookup skill>/docs.py project <library> "<question>"` |
| Microsoft, Azure, .NET, Windows docs | `python3 <folder of the docs-lookup skill>/docs.py learn "<question>"` |
| Microsoft code samples | `python3 <folder of the docs-lookup skill>/docs.py learn-code "<task>" --lang <language>` |
| One Microsoft Learn page in full | `python3 <folder of the docs-lookup skill>/docs.py learn-fetch <url>` |
| Any other library: find its ID | `python3 <folder of the docs-lookup skill>/docs.py lib <name> "<question>"` |
| Any other library: docs for a question | `python3 <folder of the docs-lookup skill>/docs.py c7 <library-id> "<question>" --tokens 1500` |
| What the project is built with, and at which versions | `python3 <folder of the docs-lookup skill>/stack.py detect` |
| Latest stable version of every dependency | `python3 <folder of the docs-lookup skill>/stack.py latest` |
| Known vulnerabilities of the pinned versions (exit 1 if any) | `python3 <folder of the docs-lookup skill>/stack.py audit` |
| The short stack note for the instructions | `python3 <folder of the docs-lookup skill>/stack.py note --write` |

`docs.py project` reads the version from the manifests and lockfiles (Python, JavaScript/TypeScript, .NET, Java/Kotlin/Android, Go, Rust, Swift/iOS), then picks the Context7 library and version tag closest to it. Its first line says what it chose: `exact`, `same major.minor`, `same major` or `latest-only` (no docs for that version, so check what changed since). If that is not the library you meant, use `lib` and `c7`.

Rules:

- Write the query in English whatever language the chat is in: the documentation it searches is English, and the search works best that way. Report the findings in the user's language.
- Ask a narrow question. Fetch a whole page only when the search excerpt is not enough.
- Never type a dependency version from memory. Add a package with the package manager (`stack.py detect` shows the command for each stack); for files you edit by hand (Maven, Gradle, a Podfile) take the version from `stack.py latest`. After you change dependencies run `stack.py audit` and fix what it reports, or say why not.
- Cite the URL you relied on in the commit message or PR when the API choice is not obvious.
- If the network is unavailable, say so and fall back to the installed package's own source, types, or `--help`.
