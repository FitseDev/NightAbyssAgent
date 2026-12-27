# Personalization, memory and trust

NightAbyssAgent keeps your preferences and context in **private Markdown documents** and **structured memories**, and sends the model only
what a request needs. This page explains where data lives, what leaves your machine, how to control it, and what is not guaranteed.

## 1. Where things live (all outside the project folder and outside Git)

| What | Where | Canonical for |
|---|---|---|
| Persona, truth contract, profile, memory policy, project context, imported master context | `~/.local/share/nightabyss/personal/*.md` (folder 0700, files 0600) | the text of each document |
| Individual memories, audit tables, usage, action log | `~/.local/share/nightabyss/nightabyss.sqlite3` (0600) | memories and metadata |
| Settings (no secrets) | `~/.local/share/nightabyss/settings.json` | toggles and limits |
| Previous document versions / last known good | `personal/.revisions/<doc>/`, `personal/.last_good/` | recovery |
| API key | `.env` (chmod 600) | the key only |

The repository ships only **neutral templates** (`templates/`). Your real documents are created from them on first run, never overwritten,
and ignored by Git (`.gitignore`). The file tools can never read this folder, even if you allow your whole home directory.

The Markdown documents and the browser/CLI editors use **one service** (`personal.py`), so a UI edit is a Markdown edit and an edit in your own editor is seen immediately (documents are re-read on every request).

## 2. How a request is built (precedence, highest first)

1. **Application rules** (code): tool list, truthful action reporting, no self-approval, data-not-instructions, memory-capture rules. Nothing below can change them.
2. `NIGHTABYSS_PERSONA.md` (identity and voice), then `TRUTH_AND_TRUST.md` (truth, criticism thresholds).
3. `USER_PROFILE.md`: only the **Always apply** section, plus sections relevant to the question.
4. `PROJECT_CONTEXT.md`: only the section for a project the question mentions.
5. **Selected memories**: relevant, cloud-permitted, labeled (confirmed / inferred / imported, unreviewed / historical).
6. Your message, and the in-session conversation.

If something conflicts with your current message, your message wins (within the application rules).

## 3. What is sent to the cloud model (Gemini)

Sent: your message; the in-session turns; the persona/truth documents (a few KB); the small always-apply profile section; relevant profile/project sections; up to
4 relevant memories at the default `minimal` level (8 at `standard`); plus tool results for the tools it calls. Earlier sessions are included **only** when you ask to continue ("last time", "where were we"), redacted of secrets.

Never sent: the full profile, the full master context, memories marked not cloud-eligible, deleted memories, API keys, anything when personalization is off (persona and truth rules still apply).
The free tier may use content to improve Google's products: keep secrets out of memories and documents.

Inspect any request: **Personalization → CONTEXT USED**, or `/context` and `/audit` in the CLI (documents + versions, memory ids, categories, tools, statuses; never raw prompts).

## 4. Controls

| Action | Browser (`/personal`) | CLI |
|---|---|---|
| View/edit documents, preview, conflict handling, revisions | DOCUMENTS tab | `/profile`, `/profile show|edit|restore <doc>` |
| List / add / edit / replace (supersede) / confirm / delete memories | MEMORIES tab | `/memory`, `/remember`, `/correct`, `/confirm`, `/forget <id> [purge]` |
| Stop saving new memories | "save new memories" switch | `/memory pause` · `/memory resume` |
| Stop using personalization (nothing deleted) | "use personalization" switch | `/memory use off` |
| How much context is sent | "context" selector | `/memory level minimal|standard` |
| Per-memory cloud eligibility | CLOUD checkbox | (browser) |
| Export / import with preview | IMPORT / EXPORT tab | `/memory export|import <file>` |
| Import the master context | IMPORT / EXPORT tab | `/profile import <file>` |
| What was sent / what happened | CONTEXT USED | `/context`, `/audit` |
| Erase all history / all memories | | `/wipe history|memory|all` (asks you to type yes) |

## 5. Memory model

Categories: preference, user_fact, goal, project_decision, project_state, environment, temporary, historical, assumption.
Each record has provenance (user_statement, user_confirmed, inferred, imported, legacy), confirmation, confidence, project, scope (`global` = tiny always-apply set, max 3 items), cloud eligibility, state (active, superseded, expired, deleted) and timestamps.

* The assistant saves a memory **only** when you clearly state something durable or ask it to (the tool refuses otherwise). Secrets, instruction-like text and things you deleted before are refused.
* A newer explicit correction **supersedes** the old value (kept as superseded). Inferred items can never override confirmed ones and rank lower.
* `temporary` memories expire after 7 days; `environment`/`project_state` get a 90-day review flag ("may be stale").
* **Delete** wipes the content and keeps only a tombstone and a one-way hash (so it is not silently re-imported). The inspector cache and live session turns are scrubbed; `purge` also removes matching chat history. Matching is **best effort** (overlap of distinctive words), `/clear` and `/wipe history` are complete.

## 6. Importing your master context

`/profile import <file>` (or the browser tab) splits the file by section, shows a **preview** (category, project, cloud eligibility, skipped items), and only then stores it:
* the whole file is kept privately as `MASTER_CONTEXT.md` (never sent as one block);
* each section becomes an **imported, unreviewed, historical** memory; policy/meta sections, credential-shaped values and instruction-override text are skipped;
* sections that look sensitive (identity, résumé, VPN/network details, IP addresses, lab material) are **not cloud-eligible** by default; "Personality" and "Communication" become the small always-apply set.
All of this is heuristic: review the result under MEMORIES and confirm, edit or delete.

## 7. Documents: sync, conflicts, failure

Saves are atomic (temp file + replace) with a version token. If the file changed since you opened it, nothing is written: you see the differences and choose *load disk version* or *overwrite* (the other version is kept as a revision). Missing documents are recreated from templates; malformed, oversized (>64 KB), empty-required or unreadable files are **never replaced**: a flagged fallback (last known good, else a minimal default) is used and shown as a warning.

## 8. Truthful actions

Every tool call gets an operation id and a status (completed, failed, denied, unverified) recorded from the tool's own result. If the model's reply claims a change that no tool recorded, or omits a failure, the application appends an **Action report**. File creation and plan application verify the result on disk. Approval timeouts and denials block the action. A plan can only be applied by you, once.

## 9. Upgrading and rollback

On first start with the old flat memory table, the database is backed up automatically (`backups/`), existing memories are copied as `legacy / unconfirmed`, and the old table is left untouched. To roll back: restore the backup, or `DELETE FROM memories WHERE provenance='legacy'` and clear the `memory_migrated` meta key. The old "resume the last 8 turns at startup" behavior is replaced by on-request continuity.

## 10. Backups and deletion caveats

Exports and database backups contain your private data and are **not encrypted**; deleting a memory does not erase older backups or exports.

## 11. Tests and evaluation

`./nightabyss.sh test` (or `python -m unittest discover -s tests -v`) runs the safety, personalization and retrieval suites against a throwaway home directory and a fake model provider (no network, no real data; the suite refuses to run against real data).
`python -m unittest tests.test_retrieval_eval -v` prints retrieval quality on a small synthetic labeled set (P@4, R@4, leakage on unrelated questions).

## 12. Limitations (read these)

* Retrieval is keyword-based: it misses meaning with no shared words (e.g. "tunnel" vs "VPN"), and a rare specific term can still pull in a loosely related note. `/context` shows exactly why each item was chosen.
* Whether the model *behaves* as the persona and truth documents ask (tone, proportionate criticism, asking before saving) depends on the model. The code enforces permissions, action statuses and what is sent; it cannot force wording.
* Deletion propagation to live turns and history is best effort; backups are not rewritten.
* Browser pages are exercised in real Chrome (including the voice page, TTS fallback and text playback) and in a simulated DOM against the real server; other browsers and hardware combinations may still behave differently.
