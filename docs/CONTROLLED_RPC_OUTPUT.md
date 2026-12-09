# Controlled creation and the OMP output budget

## Framework acceptance finding

The physical Framework ran the intended frontend, bridge, Host and OMP 19.3.0. The Host selected controlled creation and could write the timing journal. The request stopped after 36.6 seconds and 764 events at the 32 MiB cumulative standard-output ceiling. No complete `create_app` reached the Host. The older “stream updates” counter counted text and thinking fragments only. The original report has no byte totals by subtype, so it cannot attribute a share of the owner's traffic to thinking or tool arguments.

The held Host negotiated RPC protocol v2 and registered its tools using OMP's default message representation. In that mode an incremental message update includes the accumulated message and its partial copy. Sending more small pieces of one growing message can therefore cost far more than the completed message. [Held Host](https://github.com/mattatgit/Centaur/blob/332b6f0430c15f978bc516a64c695de39cc5b102/src/agent.cpp) · [Pinned upstream protocol](https://github.com/can1357/oh-my-pi/blob/828ffec8b1250c7da95df78d6ce27857ae9a8df7/docs/rpc.md#L951-L959)

## Correction

Before registering tools or sending a prompt, the Host requests `set_event_filter` with `events: null` and `messageUpdates: "delta"`. It checks the request ID, command, success flag and both echoed settings. A failed or incomplete acknowledgement ends the request before model admission. The separate, expressly authorised image-inspection request also checks the streaming mode before it can send an image.

The Host counts streamed argument fragments but executes tools only on a complete `host_tool_call`. Completed messages still supply the response and reported model. A checked submission, the original project revision, the terminal assistant message and OMP's settled prompt result are still required to commit a change. The cumulative stdout limit remains 32 MiB. The existing frame, parsed reply, draft, validation and duration limits still apply.

Per-request diagnostics now report counts and JSONL wire bytes by recognised frame type and message-update subtype, plus the UTF-8 length of streamed tool arguments. Subtype bytes are a breakdown of the message-update total. Unclassified bytes account for a partial frame or data read when a limit stopped processing. Unknown labels share a fixed counter. Creation journals record the aggregates at completion, failure or cancellation. These counters contain numbers and fixed labels only.

## Provider-free comparison

Both Hosts use the same signed OMP executable for their architecture, a disposable writing application and a deterministic HTTP responder on loopback. The responder emits 384 synthetic thinking fragments, a fragmented `create_app` argument, a submission call and a final response. The comparison checks the source, Git revision, independent Host validation and a GTK frame-clock witness for both the draft and the interactive saved application. Fixtures and test projects use disposable profiles.

The held Host stopped at revision 1 on both architectures before it received a complete tool call. The corrected Host validated and painted draft 1, independently validated the submission, committed revision 2 and handed the canvas to the interactive preview.

| CI environment | Held build, bytes at failure | Corrected build, bytes through completion | First draft paint | Accepted interactive paint |
| --- | ---: | ---: | ---: | ---: |
| Native ARM64 Linux | 33,580,681 | 631,965 | 3.964 s | 4.827 s |
| x86-64 NixOS VM under KVM | 33,580,669 | 632,028 | 6.010 s | 7.922 s |

The corrected run used **98.1% fewer stdout bytes** on each architecture, including its later validation, submission and settlement exchanges. The baseline byte count ends where the original Host stopped reading. Its hypothetical full completion size is unknown. Times are measured from the Host's creation journal for the synthetic request and do not predict live-provider latency.

Each corrected run counted 384 thinking deltas and 491 streamed tool-argument fragments. Those fragments carried 23,515 bytes of arguments across the creation and submission calls. The Host received both complete calls, six authoritative completed messages, one agent end and one settled prompt result. All bytes in each completed run were accounted for. Each evidence file includes the signed OMP path, candidate revision, GitHub artifact ID and verified archive SHA-256. [ARM64 measurements](evidence/rpc-output-budget/aarch64-linux.json) · [x86-64 measurements](evidence/rpc-output-budget/x86_64-linux.json) · [Painted draft](evidence/rpc-output-budget/draft.png) · [Interactive saved application](evidence/rpc-output-budget/accepted.png)

The first fixture repeated one value and triggered a retry before it sustained the intended stream. The final test uses distinct, reproducible fragments. Both runs used the same fixture, with OMP's ordinary protections enabled. No external provider, owner project or credentials were used.

## Failure and regression coverage

- The packaged Host and signed OMP exercised cancellation during validation and after a real canvas paint in disposable projects. Both preserved the saved revision.
- Fault-injection tests rejected a missing, rejected, wrongly correlated or full-mode acknowledgement, a restricted event list, a full snapshot after acknowledgement and a malformed JSON frame.
- An incomplete argument stream ending at EOF produced no tool execution or accepted result. A genuinely oversized sequence of valid delta frames hit the original 32 MiB cap. A single oversized frame hit the separate frame guard.
- Existing late, duplicate and unsettled results, model and image authority, private execution isolation, final Host validation and stale-Host refusal remained covered. A test with unrecognised strings verified that diagnostic output retains only fixed metric names.
- The local controlled-tools, prompts, networking and core suites passed. The experimental branch also ran the signed-runtime, private rendering and GTK integration suites on ARM64 and x86-64. [Controlled agent tool gates](https://github.com/mattatgit/Centaur/actions/runs/48231406655) · [GTK integration](https://github.com/mattatgit/Centaur/actions/runs/48231406731)

## Review disposition

The experimental candidate is [`d08b0121febe085c76ac7bbe71c77115565e03b1`](https://github.com/mattatgit/Centaur/commit/d08b0121febe085c76ac7bbe71c77115565e03b1). The transport implementation is [`18b5664`](https://github.com/mattatgit/Centaur/commit/18b566488d02c278c108875c7fa3921a48a597db). The intervening change affects the synthetic responder only. The owner-accepted sidebar chip and the verified component and runtime identity checks are preserved. Production is V0.4.2. Owner acceptance is on hold and the live model has not been retried.
