# TaskFlow 1.1.1 Worker scope and startup verification

Base: PR #10 merge f70110b. No real model requests were made.

- Windows Python 3.13: 112 tests passed (Codex 21, API agent 20, P0 11, P1 7, manager 24, batch 29).
- The large-chat fixture contains 2,001 unrelated files. The patched worker preparation copies only three approved files and never enumerates the chat root; output snapshots stay at their approved version, range references are not expanded, and the count/byte and sensitive-file boundaries remain enforced.
- Actual Windows Codex CLI 0.180.0-alpha.5.1: previous command exited at the non-Git trust check before any model request. The fixed command used a private temporary home and a loopback fake provider; the CLI emitted a thread and turn and reached the local /v1/responses endpoint. A deliberately rejected fixture response is **not** a model completion or a paid model benchmark.
- Frontend: TypeScript and Vite build; 324 layouts and 2,916 edges; DSH offline, host, inspection and light/dark worker UI fixtures passed. The additional appearance27 resize-to-1250px check timed out at the same assertion on unchanged PR #10 and this patch; the rebuilt board differs from the baseline only in the version string. This pre-existing regression is not fixed by the worker patch.
- npm pack dry-run: dsh-taskflow-local 1.1.1, 43 entries.

The user should finish existing tasks before upgrading. Real Codex/DSH inference and real desktop interaction require separate acceptance testing; this patch does not claim to have measured live model quality or performance.
