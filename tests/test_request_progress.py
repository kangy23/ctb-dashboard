"""Real measurements are scoped to their request. Never expose tool output."""
import json

import pytest

from ctb_dashboard.request_progress import measurement, progress
from test_reading import append, board, claude, event, message, read, user


def output(value):
    return {"type":"response_item","payload":{"type":"custom_tool_call_output","output":value}}


@pytest.mark.parametrize(("text", "value"), [
    ("진행[검수]: 40/100", 40),
    ("progress: 3/8", 37),
    ("진행률： 0%", 0),
    ("진행: 499/500", 99),
    ("진행: 1/1", 100),
    ("● 진행: 10%\n진행: 29%", 29),
    ("진행: 7/0", None),
    ("진행: 11/10", None),
    ("진행: 101%", None),
    ("예를 들면 진행: 3/4", None),
    ("진행: -1/2", None),
    ("진행: 10/100 혹은 3/10", None),
    ("진행: 4/5" + " "*220, None),
])
def test_measurement(text, value):
    amount = measurement(text)
    assert (amount or {}).get("percent") == value


def test_current_codex_parts_stay_private_and_update_the_correct_request(board):
    client, log = board
    append(log, event("task_started",turn_id="a"), user("진행: 45/100"),
           message("진행: 24/100","analysis"), message("진행: 42/100","commentary",role="user"))
    first = read(client)
    assert "progress" not in first["turns"][0]["requests"][0]
    append(log, message("진행[그림 검사]: 1/5","commentary"), user("다음 항목도 검사"),
           output([{"type":"input_text","text":"....진행[비공개]: 3/6\n외부비공개"},
                   {"type":"input_image","text":"진행: 5/6"}]))
    second = read(client)
    assert second["revision"] != first["revision"]
    one,two = second["turns"][0]["requests"]
    assert one["progress"]["stage"] == "그림 검사" and one["progress"]["percent"] == 20
    assert two["progress"]["stage"] == "실행 단계" and two["progress"]["percent"] == 50
    assert "비공개" not in str(second)
    append(log, output(json.dumps({"output":"진행: 4/6"})))
    third = read(client)
    assert third["revision"] != second["revision"]
    assert third["turns"][0]["requests"][1]["progress"]["percent"] == 66
    append(log, event("turn_aborted"), output("진행: 5/6"), user("새 요청"))
    a,b = read(client)["turns"]
    assert a["state"] == "stopped"
    assert a["requests"][1]["progress"]["done"] == 4
    assert "progress" not in b["requests"][0]


def test_plans_and_claude_steps(board):
    client, log = board
    steps = [{"status":s, "step":"숨겨진 본문"} for s in ("completed","in_progress","pending")]
    payload = {"type":"function_call","name":"update_plan","arguments":json.dumps({"plan":steps})}
    append(log, user("계획부터"), {"type":"response_item","payload":payload},message("정리 완료"),
           claude("새 질문"), claude([{"type":"tool_use","name":"TodoWrite",
                                     "input":{"todos":steps[:2]}}],"assistant","tool_use"))
    res = read(client)
    assert "숨겨진 본문" not in str(res)
    a, b = res["turns"]
    assert a["requests"][0]["progress"]["percent"] == 33
    assert b["requests"][0]["progress"]["percent"] == 50
    append(log, claude([{"type":"tool_result","content":[{"type":"text","text":"진행[내부]: 8/10"}]}]),
           claude([{"type":"tool_result","content":"진행: 9/10"}],isSidechain=True))
    res = read(client)
    assert "내부" not in str(res)
    assert res["turns"][-1]["requests"][0]["progress"]["percent"] == 80


def test_invalid_payloads():
    for raw in (None, 5, [], [False], "not json", {"progress":"진행: 4/5"}):
        assert progress(output(raw)) is None
        assert progress(claude([{"type":"tool_use","name":"TodoWrite","input":raw}],"assistant")) is None
        assert progress({"type":"response_item","payload":{"type":"function_call",
                         "name":"update_plan","arguments":raw}}) is None
