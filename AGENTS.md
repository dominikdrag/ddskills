# Agent rules for ddskills

Skills live in `skills/<name>/`: `SKILL.md`, plus optional `README.md`, `references/`, `scripts/`, `templates/`, `tests/` and `agents/openai.yaml`. The README's skill table lists every skill and its requirements.

## This repository is public

Everything committed here is published. Never commit:

- names of private projects, clients or people, account names, email addresses or session ids;
- absolute home-directory paths (write `~` or the `/Users/me/` placeholder);
- app data, real user content, transcripts, recordings or screenshots that show them;
- credentials, tokens or local configuration.

Examples use invented apps or the published InTouch example. Lists that name private repositories or terms stay outside the repository, in `~/.config/ddskills/` (`vendored-repos`, `private-terms`).

## How skills reach agents

- Global installs are symlinks to the main checkout: `~/.agents/skills/<name>` points at `<checkout>/skills/<name>`, and `~/.claude/skills/<name>` points at `../../.agents/skills/<name>`. A change reaches every agent when it lands on `main`.
- Link a skill globally only after it is reviewed and committed on `main`, and only from the main checkout, never from a worktree.
- Some older global installs are copies, not links. Edit the source here, never an installed copy; if an installed copy differs from `main`, tell the owner instead of overwriting it.
- Other people install with `npx skills add dominikdrag/ddskills`, which copies the package; keep each skill self-contained.

## Vendored copies in other repositories

Some app repositories keep their own copies under `.agents/skills/` and `.claude/skills/`. After a skill change lands on `main`:

1. Run `scripts/sync-vendored-skills <skill>`: a dry run listing each copy's added, changed and extra files.
2. Read `--diff`. Copies often adapt `SKILL.md` or `README.md` to their repository; keep those edits and sync only the rest, for example with `--include 'scripts/*'`.
3. `--apply` writes only copies without uncommitted changes and never commits. Commit in each app repository following its own rules.

Templates, such as `skills/build-app-map/templates/update-app-map/`, become per-app skills; carry a template change into each app copy by hand.

## Before committing

- Run `scripts/check`. It checks skill frontmatter, public content and script syntax, then runs every self-test. `scripts/check --fast` skips the tests and is enough for a change to Markdown only.
- A new self-test goes into the README "Check the helpers" list and into `TESTS` in `scripts/check`.
