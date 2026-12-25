# Security model

Studio runs on your computer, sends text to the agent programs you choose, and executes tests on code that a model has just written. This is what protects you, and what does not.

## What is protected

| Risk | Protection | Test |
|---|---|---|
| Proposed code reads or leaks your data | Tests run in a copy under the macOS sandbox: no network, no Keychain or other system services, no home folder, no writes outside the copy | `Sandbox` |
| A model edits files it should not | Work happens in a copy. Changes outside the agreed scope are refused before the project is touched | `FolderRuns`, `Edits` |
| A crash leaves half-written files | Journal, hashes, atomic replace, rollback on the next start | `Edits` |
| Your own edits are overwritten | The write starts only if every file still has the hash it had at launch | `FolderRuns` |
| More data is sent than you agreed to | The permissions are shown before launch and their digest is stored with the run. Anything beyond them waits for you with the exact text | `TextRuns` |
| Secrets are sent to a model | Files named like secrets, hidden files and everything in `.gitignore` stay out. A text that looks like a key stops the run | `AnyProject`, `TextRuns` |
| Another website controls Studio | Loopback only, checks of Host and Origin, a random token per start, a strict Content-Security-Policy | `test_server.py` |
| Model output injects markup | All text is escaped, links are limited to http and https | `ui.test.cjs` |
| The same task is paid for twice | A durable receipt is written before the first call | `Repeats` |

## What is not protected

- **Codex can read files outside the copy.** Its sandbox forbids writes and network, not reading. Use a separate system user for untrusted projects.
- **Detection of secrets is a set of patterns.** An unusual key inside an ordinary file can pass. Keep secrets out of project files.
- **What you allow to be sent goes to the provider** under its own terms.
- **The history is stored unencrypted** in `~/.factory-studio`, readable by your user. It holds full model answers and copies of the files.
- Other programs of the same user can read the page and its token. Studio is not a boundary between programs of one user.

## Reporting

Please report a vulnerability through a private security advisory on GitHub, not in a public issue.
