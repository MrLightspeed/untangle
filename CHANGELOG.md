# Changelog

<!-- markdownlint-configure-file { "MD024": { "siblings_only": true } } -->

The format follows [Keep a Changelog 1.1.0][keep-a-changelog]. Untangle uses
[Semantic Versioning][semver].

## [Unreleased]

## [0.3.0] - 2026-12-26

### Added

- See how a refactor changes calls inside a file. Paired diagrams keep matching
  destinations in the same order and show where a shared helper takes over.
- Compare up to three counts with the optional `measures` field. Each pair
  includes a label and a description of how the author measured it.

### Changed

- When file connections stay the same, the HTML report leads with available
  evidence of internal changes. Expand the wiring diagram or search the map to
  inspect the full set of connections.
- Group call paths by feature and file. Hide shared paths to focus on the
  differences between snapshots.
- Pin stable Bun 1.5.0 for contributor checks. The renderer still uses only the
  Python standard library.

## [0.2.0] - 2026-12-11

### Added

- Compare five checkout scenarios side by side in the
  [README](README.md#before-and-after).
- Trace calls within a file with `function_paths`. Supply a source root to check
  each function's declaration line against the snapshot.
- Highlight matching routes in the HTML map. Grouped routes show how many files
  match the search out of the total.
- Export the manifest structure with `--input-schema` and include a versioned
  verification report with `--check --json --report`.
- Link subsystem maps with `--subsystem` and count shared evidence once.
- Open evidence from keyboard-accessible badges, filter knots by severity or
  status, isolate features, and show only changed connections.
- Check cited lines and excerpts against source snapshots supplied with
  `--before-root` and `--after-root`.
- Record the active knot, checkpoint, task-owned edits, and pending checks so
  interrupted refactors can resume from the last verified state.

### Changed

- Use the full canvas for read-only maps and label the missing after snapshot
  **AFTER NOT RUN**.
- Split large directories into feature groups when space permits. Shared files
  still appear once in the inventory.
- Split the renderer into standard-library modules alongside the existing
  `scripts/render_map.py` entry point. Install the entire skill directory.
- Leave `after: null` for read-only audits. Report an observed result that
  matches the baseline as unchanged.
- Update the Bun runtime to 1.4.5 and refresh the pinned native tooling.
- Run the minimum-version renderer tests in the existing Ubuntu CI job. Windows
  and Ubuntu both run the behavioral tests.

### Fixed

- Include files reached through matching function paths or evidence notes in
  search results. Count each file once per snapshot.
- Hide function paths for unchanged connections when **Changed wires only** is
  selected.
- Preserve concurrent writes detected after output preflight. Keep generated
  evidence within the renderer's input limit.
- Route long handoffs around intermediate cards, show the full scope in HTML,
  and check that each example handoff cites its own source operation.
- Check local Markdown headings and reference links against distributable files
  and skip ignored contributor scratch directories.
- Restore existing map files and clean up partial outputs after an interrupted
  write. Preserve concurrent edits and report recovery copies when needed.
- Filter connections independently in each snapshot and hide each grouped wire's
  count with the wire.
- Show relevant locations in knot tooltips and keep the full location list in
  the register. This reduces the size of maps with many shared files.

## [0.1.1] - 2026-11-18

### Added

- Add the skills.sh install count badge and a GitHub issue form for sharing
  Untangle examples.

### Changed

- Use the target checkout and installed dependencies to verify unfamiliar APIs.
  Record unresolved questions and defer changes that depend on them. This
  removes the online lookup step flagged by Snyk W011.
- Simplify installation instructions.

## [0.1.0] - 2026-11-18

### Added

- Tie each fix to a maintenance edit and verify which changes it would require
  before and after. Review affected modules for work, failure handling, cleanup,
  and diagnostics.
- Refuse output paths that pass through Windows junctions or other reparse
  points.
- Show filenames when long paths would hide the distinguishing part of a node
  label. Keep full paths in the evidence inventory.
- Draw complete source-backed detours and their direct replacements with stable
  file positions and numbered handoffs. Use a readable route comparison in the
  README, with the complete wiring map linked alongside it.
- Lead comparisons with the full before/after wiring map and numbered knots,
  marking routes that occur in only one snapshot. Follow with source-based
  diagrams explaining each changed boundary.
- Explain changes with matched source excerpts, responsibility changes,
  preserved behavior, and recorded checks. Keep the full wiring map as context
  and state when its feature/file connections are unchanged.
- Show the pending report dropping two storage handoffs and storage taking over
  JSON on both read and write paths. Check the diagrams against the runnable
  checkout snapshots.
- Map features to files with source locations, coverage limits, and a ranked
  register of maintenance problems.
- Cover six knot categories and the sourced diagnostic and refactoring patterns
  listed in the [README](README.md#patterns-untangle-addresses).
- Support read-only audits and local refactoring with per-knot checkpoints,
  verification, rollback, and observed before-and-after maps.
- Render HTML, SVG, and JSON using Python's standard library. Add validation,
  output previews, structured results, and a CLI result schema.
- Protect existing outputs during writes and handled cancellation. Preserve
  concurrent edits and report recovery copies when restoration cannot complete.
- Validate bounded input before rendering and reject characters invalid in SVG.
- Include a runnable checkout example with source snapshots, shared behavior
  checks, and a generated comparison.
- Package one skill with its renderer, references, agent metadata, and MIT
  license. Keep repository tests and development tools outside the installed
  directory.
- Document Codex, Claude Code, Cursor, and GitHub Copilot installation with
  Skills CLI commands for npm and Bun, plus manual installation.
- Provide issue forms for bugs, help, and proposals. Invite pull requests after
  agreeing on the change.
- Document support, sponsorship, security reporting, and the contribution
  process.
- Share a local and CI gate for formatting, lint, Markdown, package structure,
  local links, renderer tests, and the worked example.
- Use Bun for JavaScript in CI and support both Bun and npm for contributors.
  Pin the formatter and linter locally through both lockfiles.
- Add help, non-writing plans, and structured results to contributor commands.
- Cover renderer cancellation, output recovery, concurrent edits, and launcher
  startup and signal handling without adding runtime dependencies.
- Use the package check to enforce the seven installed files and keep archives
  and development files out of the skill.

### Security

- Override the documentation toolchain's KaTeX dependency with a patched release
  for [GHSA-238p-pmpm-9mq7](https://github.com/advisories/GHSA-238p-pmpm-9mq7).

[unreleased]: https://github.com/MrLightspeed/untangle/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/MrLightspeed/untangle/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/MrLightspeed/untangle/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/MrLightspeed/untangle/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/MrLightspeed/untangle/releases/tag/v0.1.0
[keep-a-changelog]: https://keepachangelog.com/en/1.1.0/
[semver]: https://semver.org/spec/v2.0.0.html
