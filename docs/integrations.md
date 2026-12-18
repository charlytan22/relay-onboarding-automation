# Integration tests

Start with the local walkthrough in the [README](../README.md). Every export uses a manual trigger and ships without credential bindings. Keep the sample data separate from operational systems.

## Run the connector simulation

Keep the MiniLM server running. Start a second local service from the repository root.

```sh
python -m tests.mock_api
```

1. Import [RelayMockGoogle1](../workflows/RelayMockGoogle1.json) and [RelayMockSlack01](../workflows/RelayMockSlack01.json) into n8n. Both use the simulator at `127.0.0.1:5696`. Leave credentials empty.
2. Run the Google simulation, then the Slack simulation. Repeat in that order. The Google simulation creates a single test case. The Slack simulation reserves that case, checks a simulated receipt and updates the test row.
3. Open `http://127.0.0.1:5696/result` locally. Expect one case, `posts` equal to 1 and the case status `notified`. Restart the simulator for a fresh run.

The simulator rejects requests carrying an authorization header. It verifies the payload and the order of requests. It cannot test Slack installation, workspace permissions or network delivery.

## Optional Google sandbox

Use a dedicated Google test account. Enable the Gmail, Sheets and Drive APIs in the same OAuth project, add your test user and register the exact callback URL displayed by your n8n instance. Keep secrets in n8n.

The tested setup used one Gmail OAuth credential with `gmail.readonly` and `drive.file`. The Gmail permission covers the whole mailbox. The workflow narrows its search to one synthetic draft. The Sheets HTTP nodes reuse the credential for an app-created file. If the available credential cannot be restricted to these scopes, use the offline export instead of granting wider access for a demo.

1. Save a single unsent draft with no recipient or signature. Use the exact subject and one-line body below.

   **Subject**

   `Relay Sandbox ACME m02 241227`

   **Body**

   `Correction for onboarding, we have 27 employees. Please confirm today.`

2. To create a fresh workbook, bind the credential in [RelayGoogleSetup](../workflows/RelayGoogleSetup.json) and run it **once**. Each execution creates another file. Keep the workbook private. It has Cases, Clients and Readme tabs.
3. For the read-only walkthrough, import [RelayStartHere01](../workflows/RelayStartHere01.json). Bind the credential to **Find the test draft** and **Read tracker from Sheets**. Replace `PASTE_SHEET_ID` in the latter URL. The workflow stops if the draft fails the sample filter.
4. To test one case write, import [RelayGoogleSync1](../workflows/RelayGoogleSync1.json), enter the sandbox spreadsheet ID in **Sandbox settings** and bind the credential only to the Google API nodes. Leave `writeCase` false until you have inspected **Prepare the case**. A successful write with `writeCase` true appends m02 with status `preview` to Cases. Clients stays unchanged. Set it back to false after testing.
5. Inspect the Cases and Clients rows directly. Replaying this sync should stop at **Skip duplicate safely**. Never run overlapping writes to this spreadsheet.

## Optional Slack adapter

[RelaySlackDemo01](../workflows/RelaySlackDemo01.json) is a separate, disabled-by-default delivery path. It has only been tested against the local simulator. The [manifest](../slack-manifest.json) requests the bot permission `chat:write`.

A live test requires an approved, private test channel, a bot invited to that channel and an n8n Slack API credential. Bind the Google credential to the Sheets requests and Slack only to **Post one approved alert**. Set the workbook and channel IDs in **Delivery settings**. Leave `allowSend` false to inspect **Build redacted preview**. Enabling it can send a real message and change a spreadsheet row.

| State | Operator action |
| --- | --- |
| `preview` | Check the sanitized message and destination. |
| `posting` | Delivery was reserved. Verify the channel before intervening. |
| `notified` | A matching channel and receipt were returned. Skip replays. |
| `pending_retry` | Slack rejected the request. Resolve the cause before any manual retry. |
| `check_delivery` | The outcome is uncertain. Inspect the channel before deciding whether to retry. |

Do not sort the Cases tab during delivery. A timeout after a successful post can look like a failure. The workflow leaves ambiguous cases for a person to reconcile.
