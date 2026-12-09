#!/usr/bin/env python3
"""Deterministic OMP protocol peer. Only synthetic test data crosses this pipe."""

import json
import os
import sys
import time

if "--version" in sys.argv:
    print("omp/19.3.0")
    sys.exit(0)


def send(**frame):
    print(json.dumps(frame), flush=True)


def receive():
    return json.loads(sys.stdin.readline())


negotiation = receive()
assert (
    negotiation["type"] == "negotiate_protocol" and negotiation["protocolVersion"] == 2
)
send(
    id=negotiation["id"],
    type="response",
    command="negotiate_protocol",
    success=True,
    data={"protocolVersion": 2},
)
mode = os.environ["CENTAUR_RPC_FIXTURE"]
selection = receive()
assert selection == dict(type="set_event_filter", id=negotiation["id"].rsplit("/", 1)[0] + "/stream",
                         events=None, messageUpdates="delta")
filters = dict(events=None, messageUpdates="delta")
if mode == "filter-full":
    filters["messageUpdates"] = "full"
if mode == "filter-missing":
    del filters["messageUpdates"]
if mode == "filter-suppressed":
    filters["events"] = []
send(id="wrong" if mode == "filter-id" else selection["id"], type="response",
     command="set_event_filter", success=mode != "filter-rejected", data=filters)
registration = receive()
assert (
    "--no-tools" in sys.argv
    and "--no-context-files" in sys.argv
    and "--no-extensions" in sys.argv
)
names = ["read_app_files"]
if mode.startswith("draft-"):
    names += ["app_history", "edit_app", "check_app", "submit_change"]
assert [t["name"] for t in registration["tools"]] == names
send(
    id=registration["id"],
    type="response",
    command="set_host_tools",
    success=True,
    data={"toolNames": names},
)
prompt = receive()
assert prompt["type"] == "prompt" and "original-private-marker" not in prompt["message"]
send(id=prompt["id"], type="response", command="prompt", success=True)
frame = {
    "id": "r1",
    "type": "host_tool_call",
    "toolCallId": "t1",
    "toolName": "read_app_files",
    "arguments": {"file": "style.css"},
}
def stream(kind, value):
    send(type="message_update", message={"role": "assistant"},
         assistantMessageEvent={"type": kind, "delta": value})
if mode == "wire-malformed":
    print("{", flush=True)
elif mode == "wire-budget":
    for _ in range(520):
        stream("text_delta", "x" * 65536)
elif mode == "wire-frame":
    print("x" * (16 * 1024 * 1024 + 1), flush=True)
elif mode == "wire-partial-call":
    stream("toolcall_delta", '{"partial":')
    sys.exit(0)
elif mode == "wire-full-snapshot":
    send(type="message_update", message={"role": "assistant", "content": []},
         assistantMessageEvent={"type": "thinking_delta", "partial": {}})
elif mode == "normal":
    stream("toolcall_delta", "private-argument")
    stream("private-unknown-subtype", "private-payload")
send(**frame)
reply = receive()
answer = {"kind": "question", "message": "Finished."}
if mode.startswith("draft-"):

    def tool(index, name, arguments):
        send(
            type="host_tool_call",
            id=str(index),
            toolCallId="test-" + str(index),
            toolName=name,
            arguments=arguments,
        )
        result = receive()
        assert not result["isError"]

    tool(2, "edit_app", {"draft": 0, "edits": [], "windowSize": {"width": 612}})
    if mode == "draft-stop-edit":
        time.sleep(15)
    tool(3, "check_app", {"draft": 1})
    conflict = (
        {"reason": "Two requested widths differ.", "authors": ["Matt", "Saori"]}
        if mode == "draft-vote"
        else None
    )
    tool(
        4,
        "submit_change",
        {"draft": 1, "message": "Use an intermediate width.", "conflict": conflict},
    )
    if mode == "draft-crash":
        sys.exit(1)
    answer = {"kind": "submitted"}
else:
    assert (
        json.loads(reply["result"]["content"][0]["text"])["text"]
        == "original-private-marker"
    )
if mode == "cancel":
    time.sleep(15)
elif mode == "duplicate":
    send(**frame)
elif mode == "second":
    frame.update(id="r2", toolCallId="t2")
    send(**frame)
    receive()
message = {
    "role": "assistant",
    "stopReason": "length" if mode == "length" else "stop",
    "content": [{"type": "text", "text": json.dumps(answer)}],
}
send(type="message_end", message=message)
send(type="agent_end", messages=[], messageCount=1)
if mode == "after-end":
    send(type="message_end", message=message)
if mode != "incomplete":
    send(
        type="prompt_result",
        id="different" if mode == "unrelated" else prompt["id"],
        agentInvoked=True,
        status="error" if mode == "failed" else "completed",
        sessionSettled=True,
    )
if mode == "late":
    frame.update(id="late", toolCallId="late")
    send(**frame)
if mode == "fragment":
    sys.stdout.write("{")
