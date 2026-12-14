# Mitchi REST API examples

Use Node.js, Python or curl to list a Mitchi workspace’s channels. An optional command creates an unpublished text draft and validates the saved revision. [API reference](https://publisher.mitchi.app/v1/docs) · [OpenAPI JSON](https://publisher.mitchi.app/v1/openapi.json)

## List channels

In the intended workspace, open **API & MCP**, create a **REST API** key, and enable **Read workspace** (`workspace:read`). The key selects the workspace. Load it from your secret store as `MITCHI_REST_KEY` before running an example. For an interactive shell, you can paste it at a hidden prompt.

```sh
read -rs MITCHI_REST_KEY
export MITCHI_REST_KEY
```

| Example | Requirements | Command |
| --- | --- | --- |
| [Node.js](node/mitchi.mjs) | Node.js 22+ | `node node/mitchi.mjs` |
| [Python](python/mitchi.py) | Python 3.10+ | `python3 python/mitchi.py` |
| [curl](curl/mitchi.sh) | Bash, curl 7.55+, jq 1.6+ | `bash curl/mitchi.sh` |

Each command prints one JSON object per channel. It follows the API’s opaque cursor automatically, up to 50 pages of 30 channels each. Repeated cursors stop the run. Use the IDs to select a destination in the same workspace.

## Create and validate an unpublished draft

Create a separate REST API key with **Read workspace** and **Manage drafts** (`posts:write`). Use a connected Bluesky channel with text posting available. Review the channel and caption before setting the inputs.

```sh
export MITCHI_CHANNEL_ID='your_connected_channel_id'
export MITCHI_DRAFT_TEXT='The new release notes are ready.'
export MITCHI_OPERATION_ID='your_unique_operation_ref_v1'
```

Run one implementation with the explicit approval argument.

```sh
node node/mitchi.mjs draft --approve-draft
python3 python/mitchi.py draft --approve-draft
bash curl/mitchi.sh draft --approve-draft
```

Save a unique operation ID with the draft inputs before running. Use 16–112 letters, digits, hyphens or underscores. The examples derive separate creation and validation keys from it. After a timeout, run the same command with the original operation ID and identical inputs. Mitchi returns the original receipt for a replay and returns HTTP 409 if the request changed. Use a fresh ID for each intentionally new draft.

The first output line is the saved draft ID, revision and state. The next line reports validation for that revision and omits the short-lived validation token. Review the draft and any validation issues in Mitchi. A failed or invalid validation exits with an error and the draft remains saved. The draft command uses workspace-read and draft-management permissions.

## Verify offline

Run `python3 tests/test_examples.py` from the repo root with all three runtimes installed. The tests use a loopback server, fixture credentials and synthetic channels and drafts. They cover cursor encoding, approval, destination checks, stable operation keys, validation failures and redirects. A real REST key is never needed for testing.

See [SECURITY.md](SECURITY.md) for private vulnerability reporting. [API & MCP](https://web.mitchi.app/account/connections)
