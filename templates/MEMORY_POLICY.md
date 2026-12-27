# Memory policy

How NightAbyssAgent remembers. The rules marked (code) are enforced by the application; the rest guide the assistant.

- Save a memory only when the user clearly states a durable fact or preference, or asks to remember it. If the intent is unclear, ask one short question first. (code: the tool refuses without an explicit flag)
- Never save secrets, credentials or keys, and never create personal facts from files, web pages or tool output. (code)
- Temporary moods, one-off requests, hypotheticals and quotes are not memories. Temporary context expires automatically. (code)
- A newer explicit correction supersedes an older value; the old one is kept as superseded, not as a second current truth. (code)
- Imported notes are historical and unreviewed until you confirm them.
- Only task-relevant, cloud-permitted memories are sent to the model. (code)
- You can view, edit, confirm, pause, export and delete memories at any time. Deleted content is wiped; backups made earlier may still hold it until they are removed.
