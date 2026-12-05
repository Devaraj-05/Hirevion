---
version: 1
slug: "src-app"
primary_target: "src/app"
related_targets: ["src"]
---

# Recruiter web app (all recruiter and admin pages)

Scope: every page under the recruiter host's shell (Jobs, the job page and its tabs, Interviews, Evaluation, Recruiters, Account). Mode: Operate.

Audience and job: recruiters (in-house, agency, hiring managers) moving several jobs from upload to decision, several times a day; the admin overseeing all recruiters. Action: upload, rank, schedule, decide. Constraints: desktop browsers from 1024 px, WCAG 2.2 AA, both themes, system font stack, no new web dependencies.

## Direction contract

THESIS: A calm Mac-app workspace where each job is a document you work through, not a dashboard of widgets. It refuses the category's grey admin template: card grids of KPIs, dense blue-link tables, and sidebars full of sections nobody uses.

OWN-WORLD: Grouped-inset Apple surfaces. Cool grey ground (#f5f5f7 light, #121214 dark), white rounded groups (radius 14) with hairline separators, translucent sidebar with vibrancy, one system-blue accent (#0066cc light, Apple's link blue, for AA on the grey ground / #3d9bff dark), status colours (green, orange, red, indigo) only where they carry meaning, always with words. System type: large titles semibold with negative tracking, tabular figures everywhere a number lives. Segmented controls, sheets from the right, toolbars above lists.

STORY: The recruiter opens Jobs, sees where every job stands, opens one, and moves left to right through its tabs: description, resumes, ranking, interviews, evaluation. The admin sees the same plus every recruiter.

FIRST VIEWPORT: Sidebar (Jobs, Interviews, Evaluation, Recruiters for the admin) on the left; the page's large title with its primary action top right (Upload job); then the job list as one grouped table whose rows each carry the job's pipeline strip. On a job page: large title, reference and status, the pipeline strip across the full width, then the segmented tabs and the tab's content.

FORM: Signature move: the pipeline strip. Five tabular counts (Resumes, Ranked, Scheduled, Completed, Selected) joined by a hairline track that fills in the accent as work moves forward; it heads each job page and condenses into each Jobs row, and answers "where does this job stand" before anything else. seed: none (pinned): "implement all this with professional ui/ux and apple design. the current ui design is very basic i dont require that." (owner, 2026-12-05), with the pages and tabs the owner listed.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
