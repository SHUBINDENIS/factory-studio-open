# Factory Studio

**Delegate a task to AI agents and get a result you can verify.** One model does the work, another looks for mistakes, and Studio runs the tests itself. You get the result together with the reasons to trust it.

[Русская версия](README.ru.md)

![Finished task: tests went from 2 of 4 to 4 of 4, the reviewer's finding is resolved, the change is shown](docs/result.jpg)

*Demo mode: the model answers are prepared, the test runs are real.*

> Public beta, macOS first. The interface, the reports and the instructions for models are in English and Russian.

## Why

Agents grade their own homework. They report "all tests pass" when nothing ran, or quietly rewrite a test until it does. Studio treats a model's words as an opinion and accepts only what it has checked:

| A model says | Studio does |
|---|---|
| "Tests pass" | Runs the project's tests itself, before and after the change |
| "Looks good" | Sends the work to a different model and requires an answer to every serious finding |
| "I fixed the tests" | Re-runs the original tests against the new code and asks you if they fail |
| "Done", with failing tests | Refuses the verdict and returns the work |

## Try it

Python 3.10 or newer. No dependencies.

```bash
git clone https://github.com/SHUBINDENIS/factory-studio-open
cd factory-studio-open
python3 -m factory_studio --demo
```

The demo needs no accounts and no network. The model answers are prepared in advance. The processes, the file edits and the test runs are real. Choose the first suggestion on the start page.

For real work, install and sign in to at least one agent program, then run the same command without `--demo`:

- [Codex CLI](https://github.com/openai/codex)
- [Claude Code](https://code.claude.com)
- Antigravity CLI (answers and reviews only)

Studio uses the sign-in these programs already have and never asks for API keys. With two of them the review is independent. With one, Studio says plainly that the model checked itself.

## What it does

- **Fixes code** in any folder or Git project. It finds unittest, pytest, Node and npm tests on its own.
- **Checks a finished text**: paste an answer from any assistant, and another model finds the errors and returns a corrected version.
- **Runs by itself or step by step.** Auto works within the permissions of the project. Manual shows every outgoing text and every write first.
- **Speaks two languages.** The first page follows your browser, the link at the bottom left switches between English and Russian. Models answer in the language of the task.
- **Survives trouble.** Stop kills the whole process tree. After a crash finished stages are kept, and nothing is sent twice. If a plan runs out, Studio names the return date and offers another model.

## How it works

```mermaid
flowchart LR
  T[Task] --> C[Isolated copy]
  C --> W[Model A works]
  W --> R1[Studio runs tests]
  R1 --> R[Model B reviews]
  R --> D{Decision}
  D -- "failed tests or an open finding" --> W
  D -- accepted --> P[Atomic write to the project]
  P --> E[Report with evidence]
```

The project folder is touched only at the end: all files or none, and only if you have not edited them in the meantime. Originals are kept, so one button returns everything.

| Module | Responsibility |
|---|---|
| `runner.py` | The run: stages, evidence, acceptance gates, limits, recovery |
| `edits.py` | Scoped, journaled, all-or-nothing file changes |
| `checks.py` | Test runs in a sandboxed copy |
| `procs.py` | Cancellable process trees and orphan detection |
| `providers.py` | Codex, Claude Code and Antigravity adapters |
| `profiles.py` | Permissions of a project and their digest |
| `studio.py`, `server.py` | Durable job store, idempotent launch, local HTTP |
| `ui/words.js` | Turns recorded facts into plain sentences |
| `i18n.py`, `ui/ru.json` | One dictionary for the server and the page |

## Safety

Proposed code runs without network, Keychain or access to your home folder. The server listens on `127.0.0.1` and rejects other sites. Files with secrets in their names never reach a model, and a text that looks like a key stops the run. Details and known gaps: [docs/security.md](docs/security.md).

## Tests

```bash
python3 -m unittest discover -s tests
node --test tests/ui.test.cjs
```

The suite starts real processes: it kills the server in the middle of a call, checks that a grandchild in another session dies on Stop, and simulates a crash halfway through writing files.

## Limits of the beta

- Tests run only on macOS, where the system sandbox is available. On Linux Studio works but says that tests were not run. Windows is not supported.
- Codex CLI does not report which model answered, so Studio shows the requested name and says so.
- Models that only propose text can change up to 20 files per task, within a 48,000 character packet.
- Texts of a finished task (reasons, notes, the report) stay in the language they were written in.

## License

[MIT](LICENSE) © Denis Shubin
