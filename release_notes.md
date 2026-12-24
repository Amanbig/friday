# Release notes

Every version's notes are in [`release_notes/`](release_notes/), one file per version. The newest is first.

| Version | Date | Highlights |
|---|---|---|
| [v0.4.0](release_notes/v0.4.0.md) | 2026-12-24 | 4 animated HUD styles, 68% fewer tool tokens, prompt caching, a11y/DOM-first clicking, batched desktop actions, fast/strong routing, redesigned Settings & Windows drag fix |
| [v0.3.5](release_notes/v0.3.5.md) | 2026-12-07 | Mouse and keyboard control, long tasks continue, "this" means your window, Gemini 400 fix |
| [v0.3.0](release_notes/v0.3.0.md) | 2026-12-05 | MCP servers, replies spoken as they arrive, update notifications |
| [v0.2.0](release_notes/v0.2.0.md) | 2026-12-03 | Interrupt Friday by saying her name; answering a question stops it |
| [v0.1.1](release_notes/v0.1.1.md) | 2026-12-03 | Linux packages start on Ubuntu 24.04+ / Debian 13+ / Fedora 40+, hotkeys in Linux packages, smaller downloads |
| [v0.1.0](release_notes/v0.1.0.md) | 2026-12-03 | First release: voice control, 40 tools, any LLM provider, personalities, HUD and Settings |

## Making a release

1. Write `release_notes/vX.Y.Z.md`, starting with a `# Friday vX.Y.Z` title, and add a row to the table above.
   Write it for users: what's new, what changed, what to watch out for.
2. Commit it, then tag and push:

   ```bash
   git tag v0.1.0
   git push origin v0.1.0
   ```

3. The Release workflow builds every installer and publishes a GitHub Release whose description is that notes file,
   followed by a "Which file do I need?" table and GitHub's list of changes since the previous release. If the
   notes file is missing, the workflow stops before building anything.

A pre-release tag such as `v0.2.0-rc.1` can have its own `release_notes/v0.2.0-rc.1.md`. Without one it uses
`v0.2.0.md` under a "pre-release" banner, so you can test a release before the final tag.

Versions follow [semantic versioning](https://semver.org): while Friday is 0.x, a new minor version (0.2.0) may
change settings or behaviour; a patch (0.1.1) only fixes bugs.
