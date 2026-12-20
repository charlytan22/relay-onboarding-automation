# Relay · Onboarding review in n8n

A client asked to onboard **24 people**. The same email arrived twice, then a correction changed the total to **27**. The roster had 27 active employees, but the approved tracker still said 24.

Relay kept the correction, skipped the duplicate, and gave Operations a case to review. The approved headcount stayed at 24.

**[Open the interactive demo](https://charlytan22.github.io/relay-onboarding-automation/)** · [Read the one-page case study](docs/Relay-Case-Study.pdf) · [See the exported decisions](evidence/relay-decisions.csv)

The demo replays recorded results in your browser. All people and client records are fictional. No login or API key is required.

## Follow the decision

| Event | Reported | On file | What happened |
| --- | ---: | ---: | --- |
| Initial request `m01` | 24 | 24 | Onboarding can review the intake checklist. |
| Second delivery of `m01` | 24 | 24 | The repeated message ID is skipped before classification. |
| Correction `m02` in the same thread | 27 | 24 | Operations must verify the three additions. |
| Missing total `m03` | Unknown | 24 | A reviewer asks for the missing count. |

The distinction between a **message ID** and a **thread ID** matters here. Deduplicating by thread would have dropped the correction. Trusting the newest email alone would have overwritten the approved total.

```mermaid
flowchart LR
    A[Gmail test draft + original] --> B[Remove repeated IDs]
    B --> C[Local MiniLM and count extraction]
    C --> D[Merge]
    E[Google Sheets reference] --> D
    D --> F{Count matches?}
    F -->|24 vs 24| G[Onboarding checklist]
    F -->|27 vs 24| H[Operations review]
    G --> I[Export case log]
    H --> I
```

The [visual n8n workflow](workflows/RelayStartHere01.json) uses built-in nodes. Its Gmail node reads one unsent synthetic correction. Two copies of the earlier request come from a fixture. A second branch reads the tracker using the Sheets API. The **IF** node routes the two unique requests and the final **Merge** exports both decisions to CSV.

## Where AI helps

MiniLM compares each message with example requests on a local CPU. [Python](engine/semantic.py) extracts explicit headcounts and flags conflicting totals. The [routing rules](src/operations.cjs) decide which queue gets the case. The classifier has no write access.

The [extended lab](workflows/RelayOpsLab00001.json) also counts active CSV rows, extracts explicit commitments from meeting notes, retrieves a cited snippet within a simulated client scope, and prepares an operations brief. Dates use 18 December 2026 so the overdue case is reproducible.

## What the tests found

| Check | Observed result |
| --- | --- |
| [Inbox regression cases](evidence/synthetic-run.json) | 12 events, 11 unique requests, 11 expected routing decisions |
| SQLite replay | Submitting the same 11 IDs again added 0 cases and 0 extra previews |
| [Additional intent examples](evidence/paraphrases.json) | 22 of 24 handwritten English messages received the expected label |
| Roster check | 27 active people, one inactive row, one hold |
| Follow-up and retrieval | 3 distinct actions, one overdue. 3 cited answers and 2 abstentions across 5 questions. |
| [Google integration](evidence/integration-run.json) | Read one Gmail draft, wrote one preview row in a separate sync run, then read it back. The client record still said 24. |
| Slack simulation | Two passes through a local HTTP simulator produced one simulated post. No live Slack message or client email was sent. |

The classifier missed a request to onboard 19 people on Friday. The two closest intent scores were nearly tied. It also mistook a holiday-hours question for onboarding. That message had no headcount. Both went to a person for review. These small synthetic sets measure specific behaviors. Production accuracy and time savings remain unmeasured.

## Run it locally

For a quick look, open [index.html](index.html) in a browser after downloading the repository. To execute the workflows, use Python 3.12, Node.js and a local n8n instance on the same machine. I tested n8n 2.50.15. The loopback URLs assume n8n runs directly on the host.

1. Create and activate a Python virtual environment, then run these commands from the repository root.

   ```sh
   python -m pip install -r requirements.txt
   python -m engine.setup_model
   python -m engine.server
   ```

   Setup downloads and verifies a pinned quantized [MiniLM model](https://huggingface.co/Xenova/all-MiniLM-L6-v2). The server listens at `127.0.0.1:5693`. Inference stays local.

2. In n8n, import [RelayVisualDemo1.json](workflows/RelayVisualDemo1.json) and select **Execute workflow**. Open **Download case log**. Expect one READY row and one HOLD row. This version uses fixtures for Gmail and Sheets.
3. Import [RelayOpsLab00001.json](workflows/RelayOpsLab00001.json), execute it and inspect **Release gate**. The five checks should pass. Run it again to get a fresh test session.
4. For optional Gmail, Sheets and simulated Slack tests, see [Integration setup](docs/integrations.md).

Run the checks in a second terminal with the same Python environment.

```sh
python -m tests.evaluate
node tests/decisions.cjs
```

The Python suite exercises inference, roster validation, client filtering and concurrent inserts. The JavaScript suite checks the exported n8n nodes, delivery guards and shared rules. After editing [src/operations.cjs](src/operations.cjs), run `node scripts/sync-rules.cjs` to update the embedded functions, then repeat the checks.

## Before a production pilot

The Google workflows target a single agreed fixture. They assume one operator runs a sync at a time. Sheets cannot enforce uniqueness across concurrent writes. The local ledger uses a unique key per test session and message ID. A production pilot would need an authenticated client identity, a durable database constraint across runs, access controls and a human approval record for each change. The meeting parser covers explicit English commitments only.

This independent portfolio project uses fictional data throughout.
