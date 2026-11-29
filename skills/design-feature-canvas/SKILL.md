---
name: design-feature-canvas
description: "Turn proposed features for an app into a Claude Design feature canvas: phone artboards grouped by page, one row per feature, verdict notes and a linked overview; also runs option rounds (a Now row and two or more redesign options for one existing screen, then the pick) and canvases for a new app. Use when the user wants mockups, design propositions or options for feature ideas, a shortlist, a roadmap, a paid tier, a redesign of one screen or a new app in Claude Design; not for building screens in code or for syncing an App Map."
---

# Design Feature Canvas

A **feature canvas** shows proposed features of one existing app on a single Claude Design canvas: one page per group, one row of phone artboards per feature, a verdict sticky at the end of each row, and an overview artboard that links to every row. The app's shipped look is the design system; the content comes from an agreed feature list.

Each row is an isolated **lane**: the shipped app plus that one feature, so a reader sees exactly what the feature adds. Features shown together belong only in a clearly named package row (for example the paid-tier offer), never in a feature's lane.

The canvas is the deliverable. Draw artboards directly in the Design type's `.dc.html` format; intermediate HTML mockups only double the work.

Resolve this skill's installed directory as `<skill-dir>` for the helper commands. Work in one folder, `<root>`, that outlives the session: the canvas source belongs in the app repository (for example `ai-docs/designs/<YYYY-MM-DD>-<topic>/`), never a scratchpad, `/tmp` or `~/Dev/tmp`; leave the regenerable `_guide/` copies uncommitted: `<root>/_guide/` holds `tokens.md`, `contract.md`, the skeletons and copies of the type's reference pages for agents; `<root>/project/` holds the artboards and `canvas.json`, the only files published; `<root>/rows.json` collects the rows. A design folder that already exists keeps its name. Commit `project/`, `rows.json` and `options.json`.

## Steps

1. **Pin the feature list.** For each feature: what the user gets, a status (Lead / Next / Later / Bet / Frame, or the user's own scale), the evidence or score behind it, and a build size. Group features into 2–5 pages and give each a one-letter code. Done when every feature has a page, code and status, and anything deliberately not designed is listed for the overview.

2. **Collect the app's look from source.** Read the app's color assets or tokens, typography helpers and bundled fonts, and view 4–8 real screenshots (snapshot tests, simulator captures, store screenshots) of the screens the features touch. Write `tokens.md`: colors with roles, which font is used where, radii, and component sizes. Load fonts with a Google Fonts `css2` link when the family is there; otherwise upload the font files as canvas assets. Done when every color and size an artboard needs has a source value.

3. **Write the contract** from [references/contract.md](references/contract.md): the shared story, the anatomy of screens several features touch, system-surface rules, glossary terms and, for paid features, tier behaviour. Done when two agents drawing the same shared screen would draw it identically.

4. **Create the canvas and read its rules.** Run the Artifact quickstart with intent `design`, create the canvas from the returned Design `type_url` with the user's title, then read the type instructions it returns and its `artifact-type/reference/format.md` and `craft.md`, saving copies in `<root>/_guide/`. They are the authority on file format, publishing and verification; this skill adds only the process. List the user's Design System artifacts; when one belongs to this app, install and use it in place of `tokens.md`.

5. **Build two skeleton artboards**: the app's most shared screen (navigation, header, section header, rows, tab bar) and one system surface (lock screen notification or Home Screen). Use inline styles, stroke SVG icons and real controls, and leave the status-bar area empty. Run `python3 <skill-dir>/scripts/lint_artboards.py <files>`. Done when both pass and match the screenshots side by side.

6. **Fix the artboard list.** Give each feature 5–8 artboards: entry point, main flow, add or edit, one empty or edge state, a notification or system surface where the feature has one, and for paid features at least one Free and one Lapsed state. Name files `<Feature>-<Screen>.dc.html` and title them `<Code><NN> · <screen>`. Done when every feature's main flow is covered from entry to result.

7. **Draw in parallel.** Brief one agent per feature with [references/agent-brief.md](references/agent-brief.md). Each writes only its own file prefix, lints, and returns its row for `rows.json`. The coordinator alone creates, publishes and edits the index. Before a fan-out of more than about 20 boards, draw a pilot first, send the pilot renders next to the reference the user chose and wait for an OK.

8. **Review across features.** One reviewer reads every artboard against the contract and lists concrete fixes per file; route each fix to its owner or apply it, then re-lint. Done when no contract breach remains, no lane shows another feature's UI, and every file passes lint.

9. **Write the overview and the index.** Write `Main.dc.html` at 1280 px wide: the canvas purpose (proposals, not an approved plan), one card per page with a link per feature to its first artboard and its size or score, the shared rules, and the "not designed on purpose" list. Then run `python3 <skill-dir>/scripts/build_canvas.py rows.json <root>/project` to write `canvas.json` with the row layout, title notes and verdict stickies. Done when the script reports every artboard listed and every link resolved.

10. **Publish and report.** Lint, then render every new or changed board once from a path inside the checkout and look at it before publishing; say which boards you looked at. Publish `canvas.json` with `Main.dc.html` first, then every other artboard in one call. Before the first publish to an existing canvas, and after any refusal, the publishing session itself does one Artifact read with only `url`. A list, a path/paths read, or a subagent's read does not count. Every publish passes `file_path`. A page made for people other than the owner is opened once in its published form. In the turn of the first publish, register the canvas the way the repository's `update-app-map` skill says under "Design canvases" (when it has one), and commit the sources. Report the link, pages, artboard count, anything left undrawn, and that the canvas stays private until the user shares it.

## Revising

Follow the type's revising rules. Edit only the artboards the request names, re-run the lint on them, and rebuild `canvas.json` only when artboards, notes, pages or sizes change; `build_canvas.py --existing <root>/project/canvas.json` keeps the index's other keys.

## Options for one existing screen

For two or more redesign options of one shipped screen, on a new canvas or a page of an existing one:

1. Copy the screen as shipped into `<root>/project/` (from the App Map mirror, or draw it as in steps 2 and 5).
2. `python3 <skill-dir>/scripts/add_option_page.py <root> --page <id> --now <Screen>.dc.html --options A,B,C --url <canvas url>` adds a Now row and one row per option, each starting as a copy of the Now board, edits `canvas.json` by key in its own formatting and records the round in `<root>/options.json`. More boards for one option are named `<Screen>-Option<X>-<State>.dc.html`.
3. Draw the options, lint, run `python3 <skill-dir>/scripts/check_overflow.py <files>` and render them as in step 10; publish with the arguments the script printed.
4. When the user picks one: `python3 <skill-dir>/scripts/pick_option.py <root> --page <id> --keep B` moves the other options' boards to `<root>/unpicked/`, removes them and their notes from `canvas.json`, marks the pick and prints the publish arguments with the removed boards as `null`. Fix any link it warns about, publish, update the registration status, and commit.

## Row file and layout

`rows.json` holds the canvas title, the overview artboard and, per page, its rows; the schema and layout constants live in `scripts/build_canvas.py`. Layout: 390 px artboards 80 px apart, a title note 250 px above each row, the verdict sticky after the last artboard, 380 px between a row's tallest artboard and the next row.
