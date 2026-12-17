<!-- codebase-memory-mcp:start -->
For structural codebase exploration, use the installed `codebase-memory` skill.
<!-- codebase-memory-mcp:end -->

When the local Claude/Codex chat handoff is installed, Codex follows its local
`.codex/HANDOFF.md` (agent configuration is intentionally not tracked with the
product source). Claude implements, Codex reviews, and the owner approves. Use
protocol `chat-handoff/1` and runtime `.agent-handoff/`.

## Product engineering

Read docs/PROJECT_STATE.md and the current ticket in docs/tickets/ first. Both are
local, ignored files: never stage them or link to them. Retrieve only relevant
sections of docs/PROJECT_SPEC.md and ARCHITECTURE.md. ROADMAP.md is the backlog.
Codex owns requirements, architecture, prioritization and independent review;
Claude implements assigned tickets and tests. Do not change approved architecture
or expand scope without Codex review. Use complete vertical slices and concise
ticket/completion/review YAML. Omit empty fields and repeated master requirements.
Use the existing mailbox for routine coordination, including authorized sprint
transitions. Ask the owner only for actual decisions, trust or genuine recovery;
do not make the owner relay messages between functioning chats.

Preserve secret/local-state ignore rules. Never print `.env` or `.secrets`.
No private pattern uploads to external providers without explicit permission.
No competing databases, duplicate inference services or bundled models.
Preserve upstream licenses and verify capabilities before claiming completion.
Run targeted tests per ticket and broader regression at milestones. Human Verified
QA requires real physical testing. Record evidence and limitations honestly.
