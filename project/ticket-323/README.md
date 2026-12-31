# Ticket 323: Document and qualify the local Markdown OQL import

- **ID**: ticket-323
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-30

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION covers the local instructions and evidence
report for ticket-322. Keep the existing release work untouched. No deployment,
installation, publication, acceptance decision or Atlas operations.
Time budget is 120 minutes, with checkpoints every 30 minutes.

On 2026-12-30 the owner extended SESSION_EXECUTION_AUTHORIZATION to the
eight documentation findings. Move this ticket's Markdown section to an
indexed document, keep the old development URL and headings as a link map,
move all development instructions to the information guide, add the missing
Atlas links and fix the section markers in the r6.38 report. Preserve all
historical results and decisions. The separate authorized archive of the
merged ticket-224 ref cleared the index conflict.

The local continuation updates the guide to the revised ticket-322 source.
Recheck the guide, the original example and the affected document set.
Keep the Atlas records and publication boundary unchanged.

On 2026-12-31 the owner approved taking over this ticket and publishing it
through a pull request for the independent Validator. This replaces the earlier
local-only limit. Installation and execution remain outside the ticket.

## Acceptance criteria

- [x] AC-01: Explain explicit selection, output, preview, plan and the separate verification boundary using a self-contained example.
- [x] AC-02: Report the implementation revision, MD01–MD12 results, limits and a separate documentation check.
- [x] AC-03: Verify the indexed guide and previously affected documents against the live documentation standard.

## Local checks

The revised guide targets `4d0088aa0a78f7b90175f7fe55c70e0920dd39fb`.
All four commands were checked again offline. Preview, JSON export and
planning succeeded. Verification stopped with exit 1 at `needs_probe`.
The 12 cases, 29 links and seven retained headings were checked separately.
The duplicate check and both delivery plans passed for 14 documents
with zero findings and zero warnings after shortening the guide.

### Previous qualification

The CLI at `608d6e4d892027b79e0ad4ccd06403dc952e7925` compiled
`docs/ANALYSIS/MARKDOWN_OQL.md` directly. The four documented commands
produced a preview, identical printed and saved JSON, and a two-step plan.
Verification of this synthetic example stopped at `needs_probe` with exit
code 1. The built-in template also generated a matching JSON plan offline.
All 31 file-target and dependency tests passed.

The initial audit identified eight findings. The revised documentation
passed the duplicate check and both prepared delivery plans with 14
documents checked, zero findings and zero warnings. All 29 local links
resolved and seven previous headings remain available. Historical r6.38
results match after removing formatting markers. These checks do not grant
formal acceptance or publication authority.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 48/100 |
| Complexity | M |
| Estimated effort | 47 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
