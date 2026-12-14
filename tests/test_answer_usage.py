import json
import shlex
from datetime import datetime
from pathlib import Path
from ctb_dashboard import usage
from test_reading import append, board, event, user, message, claude, read

AT=int(datetime.fromisoformat("2026-12-10T01:02:03+00:00").timestamp()*1000)
SID="00000000-3333-4000-8000-000000000003"


def tokens(n):
    return {"input_tokens":n,"output_tokens":10,"cached_input_tokens":80,
            "reasoning_output_tokens":3,"total_tokens":n+10}


def count(n,total):
    return event("token_count",info={"total_token_usage":tokens(total),"last_token_usage":tokens(n)},
                 rate_limits={"limit_id":"codex","primary":{"used_percent":49.5,"window_minutes":300,"resets_at":42},
                    "secondary":{"used_percent":20,"window_minutes":10080},"secret":"PRIVATE"})


def test_codex_turn_sum_includes_cache_only_once_and_ignores_unrelated_usage(board):
    client,log=board
    append(log,event("task_started",turn_id="A"),user("첫 요청"),count(101,9800),
           {"type":"token_usage_record","payload":{"turn_id":"A","turn_token_usage":tokens(101)}},
           user("추가 요청"),message("완료"),count(203,10003),
           {"type":"token_usage_record","payload":{"turn_id":"A","turn_token_usage":tokens(304)}},
           {"type":"token_usage_record","payload":{"turn_id":"X","turn_token_usage":tokens(12345)}},
           event("task_complete",turn_id="A"),event("task_started",turn_id="B"),user("다음"))
    result=read(client)
    a,b=result['turns']
    assert len(a["requests"])==2 and a["usage"]==dict(provider="Codex",input=304,output=10,total=314,
        cache_read=80,cache_write=0,reasoning=3,limits=[dict(remaining=50.5,minutes=300,reset=42),
                                                       dict(remaining=80,minutes=10080,reset=0)],as_of=AT)
    assert "usage" not in b
    assert "PRIVATE" not in json.dumps(result)
    append(log,count(400,10403),message("끝"),event("task_complete",turn_id="B"))
    assert read(client)["turns"][1]["usage"]["total"]==400


def test_legacy_codex_uses_deltas_and_does_not_repeat_final_count(board):
    client,log=board
    append(log,user("첫 요청"),count(100,100),count(100,100),count(100,200),message("끝"))
    assert read(client)["turns"][0]["usage"]["total"]==210


def answer(uid,stop="tool_use"):
    a=claude([{"type":"text","text":"마지막"}],"assistant",stop,sessionId=SID)
    a["message"].update(id=uid,usage={"input_tokens":6,"output_tokens":20,
                           "cache_creation_input_tokens":13,"cache_read_input_tokens":100})
    return a


def test_claude_multiple_blocks_only_count_once_and_snapshot_no_cross_tab(board,monkeypatch,tmp_path):
    monkeypatch.setenv("CTB_STATE_DIR",str(tmp_path))
    client,log=board
    append(log,claude("요청"),answer("a"),answer("a"),answer("b","end_turn"))
    prior=read(client)["turns"][0]["usage"]
    assert prior==dict(provider="Claude",input=238,output=40,total=278,cache_read=200,cache_write=26,reasoning=0,limits=[],as_of=0)
    root=usage._meter_dir()
    body=dict(session_id=SID,unknown="PRIVATE",rate_limits={"five_hour":dict(used_percentage=45,resets_at=73),
            "seven_day":dict(used_percentage=0,resets_at=88),"spend_limit":{"used_usd":100.0}})
    usage.write_snapshot(dict(body,session_id="aaaaaaa1"),root,AT)
    usage.write_snapshot(body,root,AT+90000)
    assert read(client)["turns"][0]["usage"]==prior
    usage.write_snapshot(body,root,AT+350)
    latest=read(client)["turns"][0]["usage"]
    assert [r['remaining'] for r in latest['limits']]==[55,100] and latest["as_of"]==AT+350
    log_file=root/(SID+".jsonl")
    assert log_file.stat().st_mode&0o777==0o600
    assert not any(x in log_file.read_text() for x in ("PRIVATE","used_usd","spend_limit"))


def test_statusline_does_not_replace_an_existing_line(tmp_path,monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR",str(tmp_path))
    monkeypatch.delenv("CTB_CLAUDE_USAGE",raising=False)
    assert not usage.statusline_settings()
    monkeypatch.setenv("CTB_CLAUDE_USAGE","1")
    option,value=shlex.split(usage.statusline_settings())
    assert option=="--settings"
    assert Path(usage.__file__).name in json.loads(value)["statusLine"]["command"]
    (tmp_path/"settings.json").write_text('{"statusLine":{"command":"user"}}')
    assert not usage.statusline_settings()
    assert not usage.write_snapshot(dict(session_id="../../x"),tmp_path,AT)
    for invalid in (-1,True,101,"100%",float("nan")):
        assert not usage._quota(dict(used_percent=invalid),300)
