# ddskills

Agent workflows from my development practice: verifying Apple apps, transcribing recordings locally, and keeping implementation decisions readable after the conversation ends.

Sixteen skills with instructions, executable helpers, templates, and tests. Built around Codex; platform and tool requirements vary by skill.

## Start here

| If you want to… | Try | What it produces |
| --- | --- | --- |
| Verify an Apple app change with appropriate tests and clear evidence | [run-apple-verification-loop](skills/run-apple-verification-loop/README.md) | Focused checks with proof that tests ran, on the agent's own claimed simulator when one is needed |
| Turn a completed recording into a local, speaker-labelled transcript | [transcribe-diarize](skills/transcribe-diarize/SKILL.md) | Timestamped Markdown and structured speaker turns |
| Understand why an agent implemented a feature a particular way | [maintain-implementation-notes](skills/maintain-implementation-notes/README.md) | One self-contained HTML page of decisions, questions, and verification evidence |

## Install and use

Install one skill globally for Codex with the [skills CLI](https://github.com/vercel-labs/skills):

```sh
npx skills add dominikdrag/ddskills --skill maintain-implementation-notes -g -a codex -y
```

Then ask your agent:

```text
Use $maintain-implementation-notes while implementing the feature described in
specs/export.md. Keep the decisions, unresolved questions, and actual check
results in an HTML page beside the specification.
```

Replace the specification path with your own. For the other starting points:

```text
Use $run-apple-verification-loop to verify the current changes. Read this
repository's testing rules first and run the relevant checks.
```

```text
Use $transcribe-diarize on /path/to/interview.m4a. The recording is in English
and has two speakers. Keep the recording and transcript local.
```

List skills before installing, or install the whole collection:

```sh
npx skills add dominikdrag/ddskills --list
npx skills add dominikdrag/ddskills --skill '*' -g -a codex -y
```

Installation copies the skill packages; it does not install their runtime dependencies or download transcription models. Use the actual installed skill directory when running its helper scripts directly. Project-local installations and other agent hosts may use different paths.

## All skills and requirements

| Skill | Use it for | Requirements |
| --- | --- | --- |
| [maintain-implementation-notes](skills/maintain-implementation-notes/README.md) | An optional durable decision record for long or ambiguous specification work | File access; a browser for visual review |
| [run-apple-verification-loop](skills/run-apple-verification-loop/README.md) | Proportional Apple tests, snapshots, and runtime verification | macOS, Xcode and Python 3; manage-apple-simulators for tests, snapshots, and runtime checks; Device Hub and Computer Use for interactive QA |
| [manage-apple-simulators](skills/manage-apple-simulators/README.md) | A fresh simulator per agent task, physical device claims, and cleanup, so parallel agents never share a device | macOS, Xcode (`simctl`, `devicectl`) and Python 3; Device Hub and Computer Use only for interactive QA |
| [transcribe-diarize](skills/transcribe-diarize/SKILL.md) | Completed-file transcription and diarization on the Mac | Apple Silicon, Python 3, Git, Swift, FFmpeg; public model/runtime downloads; WhisperKit CLI for that engine |
| [orchestrate-implementation-run](skills/orchestrate-implementation-run/SKILL.md) | Several independent implementation slices with one integration owner | Agent delegation; optional implementation-notes skill for justified ledgers; Apple verification skill for Apple work |
| [implement-spec-tickets](skills/implement-spec-tickets/README.md) | A spec's dependency-ordered tickets built one Workflow at a time, each reviewed by a second model that a Claude agent negotiates with for up to three rounds; can run without stopping for product questions, logging every decision | Claude Code with the Workflow tool; the Codex CLI for the reviewer model; Git, Node.js and Python 3; the Apple verification skills for Apple work |
| [delegate-to-codex](skills/delegate-to-codex/SKILL.md) | One tested `codex exec` recipe for a second model's review or a Codex-generated image: explicit model, read-only sandbox, time limit, closed stdin | The Codex CLI, signed in; Perl for the time limit (built into macOS) |
| [app-social-campaign](skills/app-social-campaign/SKILL.md) | App positioning, finished social assets, captions, and a review pack | Product assets; Node.js, Playwright and Sharp for HTML artwork; Python with Pillow; FFmpeg/ffprobe for video |
| [app-store-screenshots](skills/app-store-screenshots/SKILL.md) | Screenshot copy, gallery sequencing, authentic device compositions, and checked exports | Current product evidence, real app captures, image inspection, and an appropriate renderer or design tool |
| [app-store-creative-assets](skills/app-store-creative-assets/SKILL.md) | Static product-page headers and search-results artwork, localized previews and checked delivery packs | Brand/product evidence, image inspection, a suitable renderer; optional Python 3.10+ with Pillow/ImageCms for export checks and packaging |
| [video-prompting](skills/video-prompting/SKILL.md) | Model-aware video prompts, reference-image adaptation, and prompt failure diagnosis | Scene brief; image inspection when references are supplied; official documentation for current model capabilities |
| [google-flow-video](skills/google-flow-video/SKILL.md) | Generate, resume, download and verify raw clips from existing prompts and references in Google Flow | Google Chrome with Computer Use and signed-in Flow access; image inspection; FFmpeg/ffprobe for technical checks |
| [publish-social-carousels](skills/publish-social-carousels/SKILL.md) | Publish existing carousels, resume partial batches, verify live posts and record URLs | Computer Use with signed-in social accounts; Python 3.10+ for read-only marketing manifest preparation |
| [design-feature-canvas](skills/design-feature-canvas/SKILL.md) | Mockups of proposed app features on one Claude Design canvas: a row of phone artboards per feature, verdict notes and an overview | Claude with the Artifact tool and the Claude Design canvas type; Python 3 for the lint, index and option-round helpers; Google Chrome for the overflow check and renders; agent delegation for parallel drawing |
| [build-app-map](skills/build-app-map/SKILL.md) | Every shipped screen of an existing app on one Claude Design canvas: click-through boards checked against its snapshot tests, a Design kit page of the shipped tokens, type and components, a navigation map, and the repo tools and update skill that keep it in sync with `main` | Claude with the Artifact tool and the Claude Design canvas type; Git, Python 3 with Pillow and Google Chrome for the render, drift and layout helpers; snapshot tests or real captures of the app |
| [social-campaign-lab](skills/social-campaign-lab/SKILL.md) | Parallel static campaign concepts, review decisions, and a validated handoff | Node.js and Codex task creation/coordination tools; authentic product captures |

The Markdown format can be read by other agents, but host-specific delegation, task, and UI tools need adaptation. Model selection follows the user's or host's configuration; no particular model ID is required. Install the supporting skills listed above when choosing an orchestration skill individually. Install run-apple-verification-loop and manage-apple-simulators together: the first claims its simulators and devices through the second.

## Worked example: an app campaign

The InTouch example shows how a product's visual identity and concrete use cases become a campaign. The [walkthrough](skills/app-social-campaign/references/intouch-example.md) explains the sequence, sample review, and delivery choices.

<img src="skills/app-social-campaign/references/intouch-overview.png" width="540" alt="Twelve InTouch campaign covers using cream, terracotta, and sage backgrounds, from remembering to text a friend to starting with three people.">

This is an example of creative output, not evidence of campaign performance. The included walkthrough and image are self-contained; no private app repository is needed to read them or use the skill.

## Check the helpers

From a checkout of this repository, `scripts/check` runs all of them after checking skill frontmatter, script syntax and that no home-directory path is committed (`--fast` skips the tests). One at a time:

```sh
skills/implement-spec-tickets/scripts/self_test.sh
python3 skills/run-apple-verification-loop/scripts/self_test.py
python3 skills/manage-apple-simulators/scripts/self_test.py
python3 -m unittest discover -s skills/transcribe-diarize/tests -v
python3 skills/design-feature-canvas/scripts/self_test.py
python3 skills/build-app-map/tests/self_test.py
node --test skills/social-campaign-lab/scripts/campaign-assets.test.mjs
python3 -m unittest discover -s skills/app-store-creative-assets/tests -v
python3 -m unittest discover -s skills/publish-social-carousels/tests -v
```

These checks exercise the ticket workflow's control flow with mocked agents, test-log counting with fixtures, simulator claims and cleanup with a fake `xcrun`, transcription routing/alignment with fixtures, canvas artboard lint, index building and option rounds, App Map board building, layout and drift checks on a fixture app, campaign artifact rules, and creative-image validation, preview generation and archive integrity. They do not run an Apple app, create real simulators, measure transcription accuracy, or evaluate an agent's creative judgment.

## Maintenance and license

I maintain these skills for my own work and share updates as they prove useful. Focused bug reports and improvements are welcome; include the skill, agent host, reproduction, and expected result. Remove private recordings, transcripts, credentials, and project data from reports.

[MIT licensed](LICENSE). See [third-party notices](THIRD_PARTY_NOTICES.md) for external dependencies and example assets.
