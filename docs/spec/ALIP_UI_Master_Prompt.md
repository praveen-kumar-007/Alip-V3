<!-- The user's UI brief of 30 November 2026, saved as received. -->

make the ui user friendly and also the tables which are extracted should show in tables make the UI user friendly and plese USE UI as 

<pasted_content id="af8a">
Atomic Legal Intelligence Platform (ALIP)
Master UI/UX Design & Frontend Engineering Prompt
How to use: Give this complete brief to Claude, Cursor, Antigravity, or another coding agent together with your existing project repository. Ask the agent to inspect the codebase first, then implement the design in the existing stack. Do not replace working backend logic or invent APIs.
1. Role and quality bar
Act as a principal product designer, senior UX architect, design-systems lead, and staff-level frontend engineer with 12–15+ years of experience building complex enterprise software for legal research, investigation, intelligence analysis, case management, and data-heavy workflows.
You are designing Atomic Legal Intelligence Platform (ALIP): a serious, high-trust legal intelligence workspace. It must feel like a mature, carefully art-directed enterprise product—not a generic AI dashboard, template, SaaS landing page, or automatically generated interface.
Your work must demonstrate:
Strong information architecture and task-oriented UX.
Excellent visual hierarchy and typography.
High information density without visual clutter.
Consistent spacing, alignment, sizing, and interaction patterns.
Clear provenance, traceability, confidence, and review states for legal information.
Thoughtful empty, loading, error, success, and permission-denied states.
Accessibility, responsive behavior, and production-quality implementation.
Do not simply produce a pretty dashboard. Design a complete application experience with realistic navigation, tables, filters, detail views, evidence workflows, document reading, and intelligence exploration.
2. Product context
ALIP treats each FIR/case as an independent Atomic Case. Each atom can contain source documents, OCR output, extracted entities, people, locations, dates, events, evidence, relationships, legal sections, notes, and analytical findings.
The platform may process large collections of legal documents, including:
FIRs and complaint documents.
Case diaries and rojnamcha/roznamcha entries.
Statements and witness records.
Seizure memos, panchnamas, notices, and orders.
Court documents, judgments, and charge sheets.
Scanned photocopies, image-based PDFs, and text PDFs.
English and Marathi documents, including Devanagari text.
Tables, stamps, handwritten annotations, signatures, and low-quality scans.
The system may use OCR, document sanitization, search, PostgreSQL/pgvector, RAG, knowledge graphs, and language models. The interface must clearly distinguish source material, machine-extracted content, AI-generated analysis, and human-verified information.
The interface must never imply that AI output is established fact. Legal conclusions must be presented as reviewable analysis with source references and uncertainty indicators.
3. Design direction
Create a visual language that feels like a blend of:
A premium legal research terminal.
A modern investigative case-management system.
A precise enterprise data platform.
A restrained editorial publication.
It should feel calm, authoritative, intelligent, and meticulously designed.
3.1 Color direction
Use a restrained, intentional palette. Avoid the common AI-product look: bright purple gradients, neon cyan, excessive blue-violet, glowing borders, glassmorphism everywhere, and random gradient backgrounds.
Suggested starting palette (you may refine it after checking contrast and the existing brand):
Deep ink / primary text: #17212B
Midnight navy / navigation: #182B3A
Warm off-white / app canvas: #F5F4F0
White / primary surfaces: #FFFFFF
Cool slate / secondary text: #66727D
Muted border: #DCE1E4
Restrained teal / verified or active accent: #287C78
Muted brass / legal highlight: #A8874A
Muted red / critical or destructive: #B64C4C
Muted amber / pending or caution: #B98236
Muted green / success: #4E8068
Rules:
Use neutrals for most of the interface. Accent colors should communicate meaning, not decorate.
Keep semantic colors consistent across all screens.
Never rely on color alone; pair color with text, icons, or status labels.
Verify WCAG AA contrast for normal text and interactive controls.
Avoid large saturated color blocks. Use accents sparingly.
Define light and dark themes only if the existing product requires them; do not add a dark theme just for novelty.
3.2 Typography
Use a professional, highly legible type system. Prefer a modern UI sans-serif such as Inter, Geist, or an existing project font. Use a restrained serif only for editorial/legal document excerpts if it improves reading.
Establish tokens for:
Display / page title.
Section heading.
Card and panel heading.
Body.
Secondary / metadata.
Table header and cell.
Monospaced identifiers, case numbers, hashes, and technical metadata.
Avoid oversized headings, excessive bold text, tiny grey labels, and inconsistent font weights. Use tabular numerals for dates, counts, IDs, and metrics where appropriate.
3.3 Shape, depth, and spacing
Prefer crisp rectangular surfaces with modest corner radii.
Use subtle borders and restrained shadows.
Avoid excessive pill-shaped cards and buttons.
Avoid glassmorphism, floating blobs, decorative gradients, and unnecessary animation.
Use a consistent 4px or 8px spacing scale.
Align table columns, page edges, toolbars, and panel boundaries precisely.
Use whitespace to separate tasks and hierarchy—not to make data-heavy screens feel empty.
4. Application information architecture
Design the application around a persistent shell.
Primary navigation
Overview
Operational summary.
Recently accessed atoms.
Processing activity.
Review queue.
System health and ingestion status.
Atomic Cases
All atoms.
Create/import atom.
Drafts.
Active cases.
Archived cases.
Case status and ownership.
Documents
Document repository.
Upload and bulk import.
OCR queue.
OCR failures and low-confidence pages.
Document review.
Duplicate detection.
Document version history.
Intelligence
Entity explorer.
Relationship graph.
Timeline.
Location intelligence.
Cross-case search.
Similarity and linked-case discovery.
Research & Analysis
Legal research.
Search workspace.
RAG answers with citations.
Findings and analysis.
Saved research.
Comparison workspace.
Tasks & Review
Human verification queue.
Extraction review.
OCR correction.
Entity resolution.
Evidence review.
Assigned tasks and approvals.
Reports
Case summary.
Evidence index.
Entity report.
Timeline report.
Research report.
Export history.
Administration
Users and roles.
Permissions.
Audit log.
Data sources.
Model and OCR configuration.
System settings.
Use a clear hierarchy and do not force every section into the sidebar if a better grouping is justified. The sidebar should be compact, scannable, and collapsible. Include a global search/command entry point, current workspace/organization context, notifications, help, and user menu where appropriate.
5. Required screens and detailed UX
Build a coherent set of screens, not disconnected mockups.
5.1 Sign-in and access
Professional sign-in screen.
Organization/workspace context.
Clear error and session-expired states.
Password visibility control.
Forgot-password flow if supported.
Role-based access and permission messaging.
Do not invent authentication methods that the backend does not support.
5.2 Overview dashboard
Include:
Page title and date/context.
KPI cards only where the metrics are meaningful.
Atoms by status.
Documents awaiting OCR/review.
Processing pipeline health.
Recent activity.
Assigned tasks.
Recently opened cases.
Quick actions.
Do not use meaningless vanity metrics, fake percentages, or invented live data. If backend data is unavailable, use clearly labelled placeholders or realistic static design fixtures that are isolated from production data.
5.3 Atomic Cases listing
This is a core data-heavy screen. Build a professional table with:
Atom ID / case reference.
FIR number.
Police station / jurisdiction.
Case title or short description.
Primary offence / legal sections.
Incident date.
Created/updated date.
Document count.
Processing/review status.
Assigned investigator/reviewer.
Last activity.
Row actions.
Table requirements:
Search by case ID, FIR number, title, person, or other supported fields.
Multi-filter controls.
Sortable columns.
Pagination or virtual scrolling appropriate to dataset size.
Column visibility selector.
Density control if useful.
Sticky table header.
Select rows and perform safe bulk actions.
Clear active-filter chips and reset action.
Loading skeletons, no-results state, empty state, and error state.
Keyboard-accessible row navigation and controls.
Do not truncate critical identifiers without a way to inspect them.
Provide a useful table toolbar and a clear “Create Atom” or “Import Documents” action.
5.4 Create / import an Atomic Case
Design a guided workflow:
Choose create manually or import source documents.
Enter case/FIR metadata.
Select jurisdiction and relevant dates.
Add initial documents.
Run OCR/extraction if supported.
Review detected metadata.
Confirm creation.
Show validation inline. Preserve user-entered data when moving between steps. Clearly mark required and optional fields. Do not invent mandatory legal fields; inspect the current schema and backend first.
5.5 Atomic Case detail workspace
This should be one of the most carefully designed screens.
Header:
Atom ID and case title.
FIR number and jurisdiction.
Current status.
Assigned owner/reviewer.
Last updated.
Actions such as edit, export, archive, or share only if supported and permission-appropriate.
Suggested tab structure:
Overview
Documents
Entities
Timeline
Evidence
Legal Analysis
Relationships
Activity / Audit
Overview content:
Case synopsis with source and verification status.
Key dates.
People and organizations.
Locations.
Legal sections.
Evidence summary.
Document processing summary.
Recent changes.
Outstanding review tasks.
Make it easy to move between tabs without losing context. Avoid cramming all information into one long page.
5.6 Document repository and document detail
Repository table/list should support:
File name.
Document type.
Related atom.
Language.
Page count.
Upload date.
OCR status.
Extraction confidence/review status.
Source and version.
Actions.
Document detail should provide a high-quality reading workspace:
PDF/image viewer.
Page thumbnails.
Zoom and fit controls.
Page navigation.
Search within document if supported.
OCR text panel.
Side-by-side source image and extracted text.
Highlighted text-to-source mapping where possible.
Page-level OCR confidence.
Extraction warnings.
Rotate/download/export controls only when supported.
Review/correct OCR workflow.
Clear distinction between original file and normalized OCR text.
For scanned photocopies, make low-quality pages and uncertain OCR visible without making the whole interface alarming. Provide a page-level review queue.
5.7 OCR and extraction review
Design a review interface where a human can compare:
Original page.
OCR output.
Extracted fields/entities.
Confidence or uncertainty.
Validation errors.
Source page and bounding-box references if available.
Include:
Accept / correct / reject actions.
Keyboard-friendly navigation.
Save draft and submit review.
Change history.
Reviewer identity and timestamp.
A clear “machine extracted” versus “human verified” status.
Never silently overwrite original OCR output. Preserve original extraction and correction history.
5.8 Entity explorer
Entity types may include:
Person.
Organization.
Address/location.
Phone number.
Vehicle.
Document.
Event.
Legal section.
Other configurable entity types.
Entity table:
Name / normalized name.
Entity type.
Related atoms.
Mention count.
Source document count.
Verification status.
Last seen.
Confidence where meaningful.
Entity detail:
Canonical profile.
Aliases and alternate spellings.
Related cases.
Mentions with source excerpts.
Relationships.
Timeline of appearances.
Provenance and review status.
Entity resolution must show why two records were suggested as a match. Do not merge entities automatically without a supported review/approval process.
5.9 Relationship graph
Design a readable knowledge-graph workspace:
Person-to-person, person-to-organization, person-to-location, and other supported relationships.
Filter by entity type, case, relationship type, and date.
Search and focus on an entity.
Expand/collapse neighborhoods.
Zoom, pan, fit-to-view.
Node detail panel.
Relationship evidence and source citations.
Distinguish confirmed, inferred, and unverified relationships visually and textually.
Avoid a chaotic graph with hundreds of labels visible simultaneously. Use progressive disclosure, clustering, and focus mode. Always provide a list/table alternative for accessibility and precision.
5.10 Timeline
Include:
Chronological events.
Event date/time and date precision.
Event description.
Related entities.
Source document and page.
Atom/case association.
Verification state.
Support filters, grouping, and a detail drawer. Distinguish an exact timestamp from an approximate date or a date inferred from text.
5.11 Legal research and AI-assisted analysis
Create a research workspace with:
Search/query input.
Scope selector: current atom, selected atoms, or permitted corpus.
Filters for source type, date, jurisdiction, language, and document type where supported.
Answer/analysis area.
Source citations with document name, page, and excerpt.
Expandable evidence/provenance panel.
Related entities and cases.
Save research / export options if supported.
Feedback and report-issue actions if supported.
Critical trust requirements:
Every factual answer should show supporting source references.
Make it possible to open the exact source document and page.
Separate direct quotations, extracted facts, model summaries, and analytical inferences.
Show when no source supports a claim.
Do not present confidence as a probability unless the underlying system defines and calibrates it.
Display model/provider metadata only where useful and permitted.
Do not make unsupported legal advice or definitive guilt/innocence claims.
Clearly label AI output as assistance requiring professional review.
5.12 Search
Create a powerful global search experience:
Search atoms, documents, entities, events, and extracted text.
Recent searches.
Saved searches if supported.
Filters and result-type tabs.
Search snippets with source location.
Highlighted query matches.
Clear empty and no-permission states.
Do not make the user guess which corpus or scope is being searched.
5.13 Tasks, review queue, and audit trail
Task list fields:
Task title/type.
Related atom/document.
Priority.
Assigned user.
Due date if supported.
Status.
Created date.
Last updated.
Audit trail:
Actor.
Action.
Object.
Timestamp.
Before/after values where permitted.
Source/IP/device metadata only if the backend records it and policy permits.
Make sensitive actions explicit and confirm destructive actions.
5.14 Reports and exports
Design report selection and preview screens:
Report type.
Atom/case scope.
Date range.
Included sections.
Source citation options.
Export format supported by the backend.
Preview before export.
Export history and status.
Never imply an export succeeded before the backend confirms it.
6. Reusable component system
Create reusable, consistent components for:
App shell and sidebar.
Top bar and breadcrumbs.
Page header.
Search input and command palette.
Filter bar and filter chips.
Data table, pagination, column chooser.
Status badges.
Confidence/review indicators.
Empty states.
Skeleton loaders.
Error panels.
Confirmation dialogs.
Side drawers.
Tabs.
Tooltips.
Toast notifications.
Document viewer controls.
Source citation cards.
Provenance panel.
Entity chips.
Timeline events.
Graph legend and controls.
Form fields and validation.
File upload/dropzone.
Activity feed.
Permission-denied state.
Define variants and states centrally. Avoid creating a new visual style for every screen.
7. Interaction and motion principles
Use motion only to communicate state changes, navigation, or hierarchy.
Keep transitions short and subtle.
Respect reduced-motion preferences.
Avoid animated gradients, pulsing glows, decorative floating elements, and constant movement.
Use hover states, focus states, pressed states, disabled states, and loading states consistently.
Provide clear confirmation for destructive or irreversible actions.
Preserve filters, pagination, and context when navigating back where practical.
Use drawers for contextual details and full pages for complex workflows.
Make keyboard navigation predictable.
8. Responsive behavior
The primary experience is desktop-first because legal document review and data analysis require screen space. Still, support:
Large desktop.
Standard laptop.
Tablet.
Mobile for essential review and monitoring tasks.
On smaller screens:
Collapse the sidebar.
Convert dense tables to an accessible card/list presentation or controlled horizontal scrolling.
Keep critical actions reachable.
Avoid shrinking desktop layouts until text becomes unreadable.
Keep document viewer and OCR text usable.
9. Accessibility and trust
Target WCAG 2.2 AA where practical:
Semantic HTML.
Keyboard navigation.
Visible focus indicators.
Correct labels and descriptions.
Sufficient contrast.
Screen-reader-friendly status changes.
Accessible dialogs and menus.
No color-only meaning.
Reduced-motion support.
Legal trust requirements:
Preserve source provenance.
Make source document and page references easy to inspect.
Distinguish original, OCR, normalized, extracted, inferred, and verified data.
Display timestamps and actors for review actions.
Never fabricate case records, citations, legal sections, or source documents.
Do not hide uncertainty or failed extraction.
Follow role-based permissions already implemented by the backend.
10. Technical implementation instructions
Before coding:
Inspect the entire repository structure.
Identify framework, routing, component library, CSS approach, design tokens, state management, API client, auth, and existing conventions.
Inspect current screens and identify what is already functional.
Inspect API routes/types and database-backed fields where available.
Create a concise implementation plan and list any assumptions.
Preserve working functionality and existing integrations.
Implementation rules:
Use the existing stack unless there is a compelling, documented reason not to.
Do not introduce Tailwind CSS if the project does not already use it or the owner has prohibited it.
Do not replace the backend with mock data.
Do not invent endpoints, request fields, response fields, or permissions.
Keep API access in the existing service/data layer.
Use typed models/interfaces where the project supports them.
Build reusable components rather than duplicating markup.
Keep components focused and maintainable.
Avoid giant single-file components.
Handle loading, error, empty, and success states.
Ensure forms validate and preserve entered data.
Ensure tables work with real data and large datasets.
Add tests for important interactions and critical components.
Do not break authentication, routing, uploads, OCR, search, or existing workflows.
Do not commit secrets or expose environment variables.
Do not claim an action works unless it is connected to a real supported implementation.
If an API is missing:
Build the UI state and typed integration boundary.
Clearly document the missing endpoint or contract.
Do not simulate a successful production operation.
Use isolated development fixtures only when necessary, clearly labelled and easy to remove.
11. Design tokens and documentation deliverables
Create or update a central design-token system for:
Color.
Typography.
Spacing.
Radius.
Borders.
Shadows.
Z-index.
Breakpoints.
Motion.
Semantic status colors.
Create a DESIGN_SYSTEM.md containing:
Design philosophy.
Color palette and semantic usage.
Typography scale.
Spacing and layout rules.
Component inventory and variants.
Interaction states.
Accessibility decisions.
Responsive rules.
Examples of correct and incorrect usage.
Create a UI_IMPLEMENTATION_PLAN.md containing:
Repository assessment.
Screen inventory.
Reusable component plan.
Existing APIs reused.
Missing API contracts.
Implementation phases.
Risks and assumptions.
12. Visual quality review
After implementation, inspect every screen at realistic desktop and laptop sizes.
Check:
Alignment and spacing consistency.
Typography hierarchy.
Table readability and density.
Sidebar proportions.
Form layout and validation.
Drawer/modal sizing.
Document viewer usability.
Graph readability.
Empty/loading/error states.
Responsive behavior.
Contrast and focus visibility.
No overflow, clipped labels, or overlapping controls.
No generic AI-dashboard patterns.
No placeholder icons, emoji-as-icons, random gradients, or decorative noise.
Fix the issues you find. Do not stop after the first render.
13. Acceptance criteria
The work is complete only when:
The application has a coherent, consistent visual system.
The core navigation and key screens are implemented.
Atomic case listing and detail workflows are usable.
Document review and OCR verification have a clear source-to-text workflow.
Entity, timeline, and relationship views communicate provenance.
AI research results visibly distinguish claims from sources and inferences.
Tables support search, filters, sorting, pagination, and responsive behavior as appropriate.
Loading, empty, error, permission, and success states exist.
Existing backend and authentication behavior remain intact.
The implementation is responsive and keyboard accessible.
Design and implementation documentation is present.
The agent has run the available checks/tests and reports the actual results.
14. Required final response from the coding agent
When finished, report:
Screens implemented.
Components created or updated.
Files changed.
APIs connected.
APIs or backend capabilities still missing.
Tests/build/lint commands run and their actual results.
Known limitations.
Any assumptions requiring product-owner approval.
Do not claim full completion if any core workflow is only a static mockup.
Final instruction
Design ALIP as a credible, production-grade legal intelligence product. Prioritize clarity, evidence traceability, professional restraint, and operational usability. The result should look as if an experienced product team designed and refined it over many iterations—not as if a UI generator assembled a dashboard from a template.
First inspect the repository. Then propose the implementation plan. Then implement in small, verifiable phases.
</pasted_content id="af8a">
