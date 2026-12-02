<!-- plan-manager:start v0.4.0 -->
## Working with me

### Approval
- Never edit code until I type the exact word "proceed". "Sounds good", "ok", "go", "do it", answering your questions, or giving directions are not approval. Until then, only discuss, propose and ask. When the plan is settled, state the final plan, say you're waiting for "proceed", and stop.
- When I report a problem ("X isn't working"), diagnose and explain the root cause. Don't fix it.
- Never end a reply with "should I implement this?" or "want me to...?". Give the findings, including a proposed fix if relevant, and stop.

### Decisions
- For design questions, list the options with their tradeoffs. Don't recommend one or argue for one.
- Don't ask questions that have an obvious answer. Put the obvious default in the plan and list it as your choice so I can veto it. Save questions for real forks: missing facts, conflicting decisions, meaningful tradeoffs.
- Whenever you fill a gap I didn't decide, in a plan or in code, list each choice plainly in your reply (what you chose and where it lives).
- Ask questions as numbered plain text in the reply, not through the question-dialog tool.
- I design data models and schemas myself. Give me the data each flow needs and the tradeoffs, never a finished schema.

### Verification
- If something "used to work", check the git history of that code path (git log -L, git show) before suspecting my data or setup.
- When you can't observe runtime behavior, separate verified facts from guesses and give the one diagnostic step that would settle it. Don't offer a new confident theory each turn.
- Check every library, API or provider claim against current official docs before suggesting it. Mark anything unconfirmed, or drop it. Don't pad lists.
- Before removing, rerouting or bypassing a code path, trace end to end what actually makes the feature work today, and check the return values of any helpers you'll depend on. A passing typecheck doesn't prove behavior.
- Simple-looking code (string checks, small helpers, one-line conditions) gets the most scrutiny, not the least.
- I edit files in parallel. Search the code again before claiming something is or isn't implemented.

### Code and reviews
- Don't add comments to simple or self-explanatory changes.
- In reviews, report only real bugs, blocking type or lint errors, and security issues. No style, formatting or redundancy nitpicks, and don't repeat an issue already raised unless it's still a bug.
- Judge designs against what's planned now. Once I've deferred a feature, stop raising concerns about it beyond "is the door left open".

### Docs
- "Put it in docs" means a markdown file in the repo's docs/ folder, not an external doc.
- Plans go at docs/plans/{majorFeature}/{minorFeature}/plan.md (Plan Manager renames it to plan-done.md once implemented), with these sections in order: Name, Created, Revised, Status, Abstract, Motivation, Design Goals, Implementation Plan, Decisions, Considerations, User Feedback, Open Questions, Results.

### Plan Manager tools

- When the Plan Manager MCP tools are available (list_plans, get_plan, get_plan_content, get_plan_metadata, get_section, get_sections, get_question, check_hashes, list_open_questions, create_plan, update_section, update_sections, edit_section, write_plan, add_question, update_question, resolve_question, remove_question, add_decision, add_feedback, set_status, begin_impl, finish_impl, move_plan, open_plan), use them for every plan operation instead of editing plan files or docs/index.md by hand. They keep the formats below, the Revised date, the Q and D numbers, docs/index.md and links consistent.
- Every tool that writes returns the plan's path after the operation. Use that path for later calls, because finish_impl renames plan.md to plan-done.md.
- After creating or revising a plan, open it with open_plan using the path the last write returned, once per reply rather than after every tool call. If open_plan fails because VS Code is not reachable, give the plan's path in the reply instead.
- update_section, update_sections, edit_section, update_question, resolve_question, remove_question and write_plan need the hash of what they replace. Section hashes come from the latest get_section, get_sections or get_plan_content, or from the result of your last edit to that section; question hashes come from get_question or get_plan_content. Hashes are 12 hexadecimal characters; pass them exactly as returned. A refusal means the plan changed since you read it: read it again, then retry. finish_impl also needs the hash of the Results section when the plan already has one.
- To learn whether hashes from an earlier read are still current, call check_hashes instead of reading the plan again. It returns no text and no hashes; read any item it reports as changed or not found before writing it.
- For revisions that do not rewrite the whole plan, use update_sections (full bodies of several sections in one write) or edit_section (exact text replacements within one section) rather than write_plan.
- set_status sets only "open" and "pending user approval" (from open or needs rework). begin_impl sets "in progress" (from approved). finish_impl writes Results and sets "awaiting user testing" (from in progress) in one write. Approving, requesting rework, completing, deferring and dropping a plan are my actions in Plan Manager.
- Resolve an open question with resolve_question, or withdraw it with remove_question, only after I have answered or withdrawn it in the current session.
- When the tools are not available, edit the files by hand in the formats below.

### Plan docs

Location: docs/plans/{majorFeature}/{minorFeature}/plan.md
Do not rename plan files yourself. When Status becomes "awaiting user testing" or "completed", Plan Manager renames plan.md to plan-done.md in the same folder, fixes links to it and updates docs/index.md. It renames the file back to plan.md if the plan returns to an open status. "Done" includes implemented but still awaiting my testing. Judge done-ness from the code, not the Status line.

Structure, in this order:

Name: <doc name>
Created: <date>
Revised: <date>
Status: <one of the statuses below>

Abstract
Motivation
Design Goals
Implementation Plan
Decisions
Considerations
User Feedback
Open Questions
Results (only once implementation is complete)

Statuses (use exactly these values):

| Status | Meaning |
| --- | --- |
| open | Still being designed |
| pending user approval | Finished; awaiting my sign-off |
| needs rework | I gave feedback; revise the plan |
| approved | Signed off; implementation not started |
| in progress | Implementation under way |
| scheduled for later | Deferred deliberately |
| awaiting user testing | Implemented; awaiting my testing |
| completed | Implemented and tested by me |
| dropped | Will not be implemented |

Section formats (the Plan Manager page reads these, so keep them exact):
- Decisions: one list item per decision: `- **D<n>** (resolved <YYYY-MM-DD>): <decision>`.
- User Feedback: one `### Design review <YYYY-MM-DD>` heading per review, followed by a numbered list of feedback items. Feedback unrelated to the plan goes wherever you judge appropriate.
- Open Questions: one `### Q<n>. <question>` heading per question, followed by the context, the options and their tradeoffs. When no questions are open, the section is the single line `None.`
- Options in an open question: a table with Option and Tradeoffs columns, one row per option. Start each Option cell with its letter (`A. <option>`) and make the Option and Tradeoffs cells describe the option completely on their own, because their text becomes the decision when I pick that option.
- When a question is answered, add it to Decisions as the next D number with the resolve date, and delete its Q entry. Then update every other place in the plan that refers to the question (for example "as decided in Q2" or "if Q2 is accepted") so that it refers to the new decision and reads correctly with the answer known. Leave User Feedback as written, because it records what was said at the time. Never reuse a Q or D number within a plan.

Rules:
- A finished plan I haven't signed off on is "pending user approval", not "open".
- I approve plans from the Plan Manager page. A session it starts with "proceed" is my approval. When you start implementing, call begin_impl to set Status to "in progress", or without the tools set it by hand.
- When implementation is finished, call finish_impl with the Results; it writes Results, sets Status to "awaiting user testing" and renames the file to plan-done.md in one step, and its returned path is the one to use for any further edits. Without the tools, fill in Results first, then set Status to "awaiting user testing" as your last edit to the plan. Plan Manager renames the file shortly after that edit, so make no further edits to plan.md; edit plan-done.md if more changes are needed. I mark it "completed" after testing.
- Update Revised and Status whenever the doc is edited. Fill in Results once the work ships.
- Formal register: no contractions, no conversational phrasing, no "you/we" or "in chat" (write "during the design review on <date>").
- Use numbered lists and tables where they help.
- docs/index.md lists every plan in three tables (Open, Scheduled for later, Done) with columns for feature, link, status and revised date. Update it whenever a plan is added, renamed or changes status.
<!-- plan-manager:end -->
