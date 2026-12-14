"""Private, session-specific result feed for the console.

List requests only read appended transcript rows. Binary payloads are read back
at their recorded offsets when selected. The browser never supplies a file path.
"""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import threading
import time
import zipfile
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote

from . import answer_source as source
from . import visualize
from .reading import Conversation

LIMIT = 120
MAX_FILE = 32 << 20
MAX_LINE = 47 << 20
MAX_TABLE = 8 << 20
MAX_ROWS, MAX_COLS, MAX_TEXT = 1500, 90, 1_000_000
FORMATS = {"png": "image", "jpg": "image", "jpeg": "image", "gif": "image",
           "webp": "image", "csv": "table", "tsv": "table", "xlsx": "table",
           "pdf": "pdf"}
EXT = "(?:" + "|".join(FORMATS) + ")"
# Markdown links with spaces and ordinary local file names, including Hangul.
_LINK = re.compile(r"\]\(<?([^<>\n]{1,1024}?\." + EXT + r")>?(?:\s+[\"'][^)\n]*[\"'])?\)", re.I)
_LITERAL = re.compile(r"(?<![\w.:/\\%~-])((?:~/|/|\./)?[\w+%@~()./-]{1,768}\." + EXT + r")(?![\w./])", re.I)
_DEST = re.compile(
    r"(?:\b(?:savefig|imsave|imwrite|save|to_csv|to_excel|to_parquet|write_image|write_html|PDFSurface|PdfPages|Canvas|writeFileSync)"
    r"\s*\(\s*(?:[A-Za-z_]\w*\s*/\s*)?|(?:Add|Update) File:\s*|(?:^|[ \t])>>?\s*|"
    r"\b(?:file_path|output_file|output_path)\b[\"']?\s*[:=]\s*)"
    r"['\"]?([^'\"\n,<>|;]{1,768}?\." + EXT + r")(?=[\s'\"\),;]|$)", re.M | re.I)
_TABLE_RULE = re.compile(r"^:?-{2,}:?$")
_MIME = {"png":"image/png", "jpeg":"image/jpeg", "jpg":"image/jpeg", "gif":"image/gif",
         "webp":"image/webp", "csv":"text/csv", "tsv":"text/tab-separated-values",
         "xlsx":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "pdf":"application/pdf"}
_MARKDOWN = chr(96)
_MISSING = "이 세션의 결과를 찾지 못했습니다."


def key(*bits) -> str:
    return hashlib.sha256("\0".join(map(str, bits)).encode()).hexdigest()[:24]


def stamp(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except (ValueError, OverflowError, OSError):
        return 0.


def _name(path):
    return str(path).rsplit("/",1)[-1][:160]


def _ext(path):
    return str(path).rsplit(".", 1)[-1].lower()


def _file_location(cwd, value):
    """Lexically confine files to the project. _open uses O_NOFOLLOW on each component."""
    if not cwd or not isinstance(value, str) or len(value) > 1500:
        return None
    p = unquote(value.strip()).removeprefix("sandbox:")
    if p.startswith("~/"):
        p = str(Path.home()) + p[1:]
    root = Path(cwd)
    if not root.is_absolute() or root in (Path("/"), Path.home(), Path("/tmp")):
        return None
    if _ext(p) not in FORMATS or any(ord(c) < 32 for c in p) or "\\" in p or ":" in p:
        return None
    try:
        relative = (root / p).relative_to(root)
    except ValueError:
        return None
    if not relative.parts or len(relative.parts)>24 or any(t.startswith(".") or t in
            ("node_modules", "__pycache__", "venv", "site-packages") for t in relative.parts):
        return None
    return root, relative


def _open(root, rel):
    # Avoid following a replaced file, directory symlink, FIFO or device.
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open(root, flags | os.O_DIRECTORY)
    try:
        for component in rel.parts[:-1]:
            nxt = os.open(component, flags | os.O_DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = nxt
        handle = os.open(rel.name, flags | os.O_NONBLOCK, dir_fd=fd)
    finally:
        os.close(fd)
    try:
        s = os.fstat(handle)
        if not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid() or s.st_nlink != 1 or not (0 < s.st_size <= MAX_FILE):
            raise OSError("not a previewable result")
        return os.fdopen(handle, "rb")
    except Exception:
        os.close(handle)
        raise


def _version(f):
    s = os.fstat(f.fileno())
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)


def _split(line):
    return [re.sub(r"(?<!\\)(?:\*\*|"+_MARKDOWN+r")", "", v.strip()).replace(r"\|","|")
            for v in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def _tables(text):
    """Plain display cells only. Never render transcript markup as HTML."""
    rows, in_code, last = [], False, ""
    for line in text.splitlines() + [""]:
        line = line.strip()
        if line.startswith((_MARKDOWN*3, "~~~")):
            in_code = not in_code
        if not in_code and "|" in line and len(line) <= 30000:
            if len(rows) < MAX_ROWS+3:
                rows.append(line)
            continue
        if len(rows) >= 2:
            head, rule = _split(rows[0]), _split(rows[1])
            if len(head) == len(rule) and all(_TABLE_RULE.fullmatch(t) for t in rule):
                title = last if last and len(last) <= 64 else " · ".join(head[:3])
                yield title or "답변 표", [head] + [_split(x) for x in rows[2:]]
        rows = []
        if line and not in_code:
            last = line.strip("#* ").strip()


def _images(row):
    """Tool response images, generated images; never extract the user's attachments."""
    payload = row.get("payload") or {}
    if row.get("type") == "response_item":
        typ = payload.get("type")
        if typ == "image_generation_call" and isinstance(payload.get("result"), str):
            yield "image/png", payload["result"]
        if typ not in ("function_call_output", "custom_tool_call_output"):
            return
        chunks = payload.get("output")
        for part in chunks if isinstance(chunks, list) else ():
            if not isinstance(part, dict) or part.get("type") not in ("input_image", "output_image"):
                continue
            url = part.get("image_url")
            if isinstance(url, str) and url.startswith("data:image/"):
                media, sep, data = url[5:].partition(";base64,")
                if sep:
                    yield media, data
    elif row.get("type") in {"assistant","user"} and not row.get("isSidechain"):
        blocks = (row.get("message") or {}).get("content")
        for block in blocks if isinstance(blocks, list) else ():
            if not isinstance(block, dict):
                continue
            parts = block.get("content") if block.get("type") == "tool_result" else (
                [block] if row["type"]=="assistant" else [])
            for part in parts if isinstance(parts, list) else ():
                if not isinstance(part,dict) or part.get("type") != "image":
                    continue
                src = part.get("source") or {}
                if src.get("type") == "base64" and isinstance(src.get("data"),str):
                    yield src.get("media_type"), src["data"]


# A script can be written in several tool calls before it is run. Track only
# explicit output targets, never enumerate a project or execute recorded code.
_ASSIGN = re.compile(
    r"(?m)^\+?[ \t]*([A-Za-z_]\w{0,39})[ \t]*=[ \t]*"
    r"(?:(?:(?:pathlib\.)?Path\([ \t]*)|(?:([A-Za-z_]\w{0,39})[ \t]*/[ \t]*))?"
    r"""['"]([\w +@%~()./-]{1,640})['"][ \t]*\)?[ \t]*(?=$|[;#])""")
_WRITE_OPEN = re.compile(
    r"""\bopen\(\s*['"]([^'"\n]+?\."""+EXT+r""")['"]\s*,\s*(?:mode\s*=\s*)?['"][wax][bt+]*['"]""",re.I)
_NAMED_WRITE = re.compile(
    r"\b(?:savefig|imsave|imwrite|save|to_csv|to_excel|write_image|PDFSurface|PdfPages|Canvas|writeFileSync)"
    r"\s*\(\s*(?:str\(\s*)?([A-Za-z_]\w{0,39})(?:\s*/\s*"
    r"""(?:['"]([\w +%@~()./-]{1,640}\."""+EXT+r""")['"]|([A-Za-z_]\w{0,39})))?\s*(?=[,)])""",re.I)
_HELPER_OUTPUT = re.compile(r"""['"]([\w +%@~().-]{1,160}\."""+EXT+r""")['"]""",re.I)


def _destinations(text, aliases):
    for name, parent, part in _ASSIGN.findall(text):
        if parent and parent not in aliases and parent not in {"ROOT","PROJECT_ROOT","CWD"}:
            aliases.pop(name,None)
            continue
        dest = str(Path(aliases.get(parent,"."))/part)
        if len(dest) <= 768:
            aliases[name] = dest
        if len(aliases)>64:
            aliases.pop(next(iter(aliases)))
    for match in _DEST.finditer(text):
        # OUT / 'a.png' is not also a write to ./a.png.
        if not match.group(0)[:match.start(1)-match.start()].rstrip("'\" ").endswith("/"):
            yield match.group(1)
    yield from _WRITE_OPEN.findall(text)
    for var, child, param in _NAMED_WRITE.findall(text):
        if var not in aliases:
            continue
        folder = Path(aliases[var])
        if child:
            yield str(folder/child)
        elif param and param in aliases:
            yield str(folder/aliases[param])
        elif param in ("name","filename","fname"):
            # save(frame, "표.csv") helper backed by to_csv(ARCHIVE / name).
            for leaf in _HELPER_OUTPUT.findall(text)[-48:]:
                yield str(folder/leaf)
        elif not param and _ext(folder) in FORMATS:
            yield str(folder)


def _texts(row):
    """Assistant-visible messages and explicit tool destinations, never tool stdout."""
    if row.get("type") == "response_item":
        p = row.get("payload") or {}
        if p.get("type") == "message" and p.get("role") == "assistant" and p.get("phase") not in ("analysis","reasoning"):
            for block in p.get("content") or []:
                if isinstance(block,dict) and block.get("type") == "output_text":
                    yield "answer", block.get("text") or ""
        if p.get("type") in ("function_call","custom_tool_call"):
            s = p.get("arguments") or p.get("input") or ""
            if not isinstance(s,str):
                return
            if p.get("name") in ("send_message_to_user_async","send_message"):
                try:
                    message = json.loads(s)
                    if isinstance(message,dict) and isinstance(message.get("message"),str):
                        yield "answer", message["message"]
                except ValueError:
                    pass
            elif p.get("name") in ("exec","exec_command","apply_patch","shell","shell_command","write_file"):
                yield "dest", s.replace("\\n","\n").replace('\\"','"')
    elif row.get("type") == "assistant" and not row.get("isSidechain"):
        content = (row.get("message") or {}).get("content")
        if isinstance(content,str):
            yield "answer", content
        for p in content if isinstance(content,list) else ():
            if not isinstance(p,dict):
                continue
            if p.get("type")=="text":
                yield "answer", p.get("text") or ""
            if p.get("type")=="tool_use":
                inputs = p.get("input") or {}
                if p.get("name") in ("Write","Edit","MultiEdit"):
                    yield "path", inputs.get("file_path","")
                if p.get("name")=="Bash":
                    yield "dest", inputs.get("command","")


@dataclass(frozen=True)
class Item:
    id: str
    kind: str
    title: str
    ts: float
    payload: tuple
    origin: str
    turn: str = ""

    def public(self):
        value = dict(id=self.id, kind=self.kind, title=self.title, time=int(self.ts*1000),
                     origin=self.origin)
        if self.turn:
            value["turn"] = self.turn
        if self.kind == "visual":
            value["visual_id"] = self.payload[0]
        return value


def _put(entries, k, v):
    entries[k] = v
    entries.move_to_end(k)
    while len(entries) > LIMIT:
        entries.popitem(last=False)

class Transcript:
    """Per-rollout incremental index. A partial last JSONL row is retried."""
    def __init__(self, path):
        self.path = path
        self.cursor = 0
        self.inode = None
        self.mtime = -1
        self.cwd = ""
        self.events = OrderedDict()
        self.files = OrderedDict()
        self.aliases = {}
        self.lock = threading.Lock()
        self.conversation = Conversation()

    def _record(self, row, offset):
        when = stamp(row.get("timestamp"))
        self.conversation.record(row, key(self.inode, offset), int(when * 1000))
        turn = self.conversation.current_id
        if row.get("type")=="session_meta":
            root = (row.get("payload") or {}).get("cwd")
            self.cwd = root if isinstance(root,str) else ""
        elif not self.cwd and row.get("type") in ("assistant","user") and isinstance(row.get("cwd"),str):
            self.cwd = row["cwd"]
        for i,(mime,data) in enumerate(_images(row)):
            if mime not in _MIME.values() or not mime.startswith("image/") or not data:
                continue
            identity = key("img",data)
            if identity not in self.events:
                loc = (self.path, self.inode, offset, i)
                _put(self.events, identity, Item(identity,"image", "대화 이미지",when,loc,"inline",turn))
        for mode, text in _texts(row):
            if not isinstance(text,str) or not text:
                continue
            if mode=="answer":
                for title,grid in _tables(text):
                    identity=key("md",grid)
                    _put(self.events, identity, Item(identity,"table",title[:100],when,
                                                     (_grid(grid),),"inline",turn))
                if "visualize" in text:
                    for ref in visualize.refs_from_lines([json.dumps(row)]):
                        identity = key("visual",ref["id"])
                        _put(self.events,identity,Item(identity,"visual",ref["title"] or "시각화",
                                                      when,(ref["id"],),"inline",turn))
                refs = _LINK.findall(text)
                cleaned = _LINK.sub("]",text)
                refs += [s for s in cleaned.split(_MARKDOWN)[1::2] if _ext(s) in FORMATS]
                refs += _LITERAL.findall(cleaned)
            elif mode=="dest":
                refs = list(_destinations(text, self.aliases))
            else:
                refs = [text]
            for ref in refs[-LIMIT:]:
                pair = _file_location(self.cwd, ref)
                if not pair:
                    continue
                # A tool mentioning an old input is not a new result. A linked
                # file in an assistant reply is intentionally shown even if older.
                old = self.files.get(pair)
                visible = mode == "answer" or (old and old[1])
                owner = turn if mode == "answer" or not old else old[2]
                _put(self.files, pair, (when if not old else old[0], bool(visible), owner))

    def update(self, conversations=None):
        with self.lock, open(self.path, "rb") as f:
            info = os.fstat(f.fileno())
            inode = (info.st_dev, info.st_ino)
            if (self.inode != inode or info.st_size < self.cursor or
                    (info.st_size == self.cursor and self.mtime != info.st_mtime_ns)):
                self.conversation = Conversation()
                self.events.clear()
                self.files.clear()
                self.aliases.clear()
                self.cwd = ""
                self.cursor = 0
                self.inode = inode
            self.mtime = info.st_mtime_ns
            f.seek(self.cursor)
            while f.tell() < info.st_size:
                start = f.tell()
                raw = f.readline(MAX_LINE+1)
                if len(raw)>MAX_LINE:
                    while raw and not raw.endswith(b"\n"):
                        raw = f.readline(1<<20)
                    if not raw.endswith(b"\n"):
                        break
                    self.cursor = f.tell()
                    continue
                if not raw.endswith(b"\n"):
                    break
                self.cursor = f.tell()
                if not any(k in raw[:256] for k in (b'"session_meta"', b'"response_item"', b'"assistant"', b'"user"')):
                    # Claude can put the type after a long metadata prefix.
                    # Codex prompt events are distinct from injected user context.
                    if not ((b'"message"' in raw and (b'"assistant"' in raw or b'"user"' in raw))
                            or any(tag in raw[:1024] for tag in (b'"UserMessage"', b'"user_message"',
                                     b'"token_usage_record"', b'"token_count"',
                                     b'"task_started"', b'"task_complete"', b'"turn_aborted"'))):
                        continue
                try:
                    row = json.loads(raw)
                    if isinstance(row,dict):
                        self._record(row,start)
                except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
                    continue
            if conversations is not None and not self.conversation.child:
                conversations.append(self.conversation.public())
            found = list(self.events.values())
            files = list(self.files.items())
        for (root, rel), (when, visible, owner) in files:
            try:
                with _open(root,rel) as f:
                    version = _version(f)
            except (OSError,ValueError):
                continue
            mt = version[-1]/1e9
            if not visible and when and mt < when-3:
                continue
            # Do not promote a partial file during a write. A renderer also
            # rechecks the version after reading, before sending any bytes.
            if mt > time.time()-.45:
                continue
            identity = key("file",root,rel,version)
            found.append(Item(identity, FORMATS[_ext(rel)], rel.name[:160],
                              max(when,mt) if visible else mt,(root,rel,version),"file",owner))
        return found


@lru_cache(maxsize=12)
def _log(path):
    return Transcript(path)


def _state_file(home, name, cwd, title):
    """Match an app-server-backed Codex tab only by unique full title + project."""
    import sqlite3
    home = Path(home)
    if not cwd or not title or not name.startswith(("codex_", "codex-")):
        return []
    title = re.sub(r"^[^\w]+", "", title.split(" | ",1)[0]).strip()
    if len(title)<4:
        return []
    databases = sorted(home.glob("state_[0-9]*.sqlite"),key=lambda p:p.stat().st_mtime, reverse=True)
    if not databases:
        return []
    try:
        db=sqlite3.connect(databases[0].as_uri()+"?mode=ro", uri=True, timeout=.25)
        try:
            rows = db.execute("SELECT id,rollout_path FROM threads WHERE cwd=? AND archived=0 "
                              "AND name=? LIMIT 2", (cwd,title)).fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return []
    if len(rows)!=1:
        return []
    ident, filepath=rows[0]
    if not filepath or not re.fullmatch(r"[0-9a-fA-F-]{36}",ident or ""):
        return []
    candidate = Path(filepath).resolve()
    if not candidate.is_relative_to((home/"sessions").resolve()) or not candidate.is_file():
        return []
    if not candidate.name.startswith("rollout-") or not candidate.name.endswith("-"+ident+".jsonl"):
        return []
    return [str(candidate)]


def _codex_frontend(name, command, cwd):
    if command in ("codex", "node"):
        return True
    if command not in ("bash", "zsh", "sh", "fish"):
        return False
    # A shell wrapper may still own the pane. Require its only Codex
    # descendant to be running in the very same project before matching title.
    _, pid = source.pane_of("=" + name + ":")
    children = [p for p in source.descendants(pid) if source._comm(p, "/proc") == "codex"]
    try:
        return len(children) == 1 and os.readlink(f"/proc/{children[0]}/cwd") == cwd
    except OSError:
        return False


def transcripts(name):
    kind = source.agent_of(name)
    # A vanished tab must not resolve to another session with a shared prefix.
    target = "=" + name + ":"
    if kind == "claude":
        return [source.claude_transcript(target)[0]]
    if kind != "codex":
        raise source.AnswerError(404,_MISSING)
    try:
        return source.codex_rollouts(target)
    except source.AnswerError:
        # A TUI attached to a separate app server holds no open rollout FD.
        # Use the exact current pane title, never the newest file in a directory.
        meta = source._tmux("display-message","-p","-t",target,
                            "#{session_name}\t#{pane_current_command}\t#{pane_current_path}\t#{pane_title}")
        fields = (meta or "").rstrip("\n").split("\t",3)
        if len(fields)==4 and fields[0]==name and _codex_frontend(name, fields[1], fields[2]):
            root = os.environ.get("CODEX_HOME") or Path.home()/".codex"
            hit = _state_file(root,name,fields[2],fields[3])
            if hit:
                return hit
        raise


def _items(name, conversations=None):
    found = {}
    for path in transcripts(name):
        try:
            for item in _log(path).update(conversations):
                if item.id not in found or found[item.id].ts < item.ts:
                    found[item.id] = item
        except OSError:
            continue
    return sorted(found.values(), key=lambda v:v.ts)[-LIMIT:]


def listing(name):
    return [x.public() for x in _items(name)]


def reading(name):
    conversations = []
    items = [x.public() for x in _items(name, conversations)]
    # More than one primary rollout is ambiguous. Never combine their chats.
    return items, conversations[0] if len(conversations) == 1 else []


def _grid(iterable):
    rows, more, chars = [], False, 0
    for r in iterable:
        if len(rows) >= MAX_ROWS+1 or chars>=MAX_TEXT:
            more = True
            break
        cells=[]
        for value in r:
            if len(cells)>=MAX_COLS or chars>=MAX_TEXT:
                more=True
                break
            v="" if value is None else str(value)
            more |= len(v)>2048
            v=v[:2048]
            chars+=len(v)+1
            cells.append(v)
        if cells:
            rows.append(cells)
    return {"rows":rows,"limited":more}


def _table(data, ext):
    if len(data)>MAX_TABLE:
        raise source.AnswerError(413,"표가 8 MB를 넘습니다. 원본으로 확인해 주세요.")
    if ext=="xlsx":
        try:
            import openpyxl
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if len(z.infolist())>1000 or sum(e.file_size for e in z.infolist())>32<<20:
                    raise ValueError("large workbook")
            wb=openpyxl.load_workbook(io.BytesIO(data),read_only=True, data_only=True, keep_links=False)
            try:
                sheet=next(s for s in wb.worksheets if s.sheet_state=="visible")
                grid=_grid(sheet.iter_rows(values_only=True))
                grid["sheet"]=sheet.title
                return grid
            finally:
                wb.close()
        except Exception as err:
            raise source.AnswerError(422,"첫 시트를 읽을 수 없습니다. 원본을 확인해 주세요.") from err
    try:
        try:
            text=data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text=data.decode("cp949")
        if "\x00" in text:
            raise ValueError
        return _grid(csv.reader(io.StringIO(text,newline=""), delimiter="\t" if ext=="tsv" else ","))
    except (ValueError,csv.Error) as err:
        raise source.AnswerError(422,"표의 인코딩이나 형식을 확인해 주세요.") from err


def _pdf(data, page):
    """Render one PDF page at a time. No document scripts run in the dashboard."""
    try:
        info=subprocess.run(["pdfinfo","-"],input=data,capture_output=True,timeout=6,check=True,
                            env={**os.environ,"LC_ALL":"C"})
        count=int(re.search(rb"(?m)^Pages:\s*(\d+)",info.stdout)[1])
        if not (1<=page<=count):
            raise source.AnswerError(404,"없는 페이지입니다.")
        doc=subprocess.run(["pdftoppm","-png","-singlefile","-scale-to","1750",
                            "-f",str(page),"-l",str(page),"-"],
                            input=data,capture_output=True,timeout=10,check=True)
        if not doc.stdout.startswith(b"\x89PNG"):
            raise ValueError
        return doc.stdout, "image/png", {"X-Result-Pages":str(count)}
    except (OSError,ValueError,TypeError,subprocess.SubprocessError) as err:
        raise source.AnswerError(422,"이 PDF의 미리보기를 만들 수 없습니다. 원본을 확인해 주세요.") from err


def _image(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a",b"GIF89a")):
        return "image/gif"
    if data.startswith(b"RIFF") and data[8:12]==b"WEBP":
        return "image/webp"
    raise source.AnswerError(422,"그림을 읽을 수 없습니다.")


def read(name, identity, page=1, download=False):
    """(plain JSON grid or bytes, media type, headers) from this tab's own index."""
    if not re.fullmatch(r"[0-9a-f]{24}",identity):
        raise source.AnswerError(404,_MISSING)
    item=next((x for x in _items(name) if x.id==identity),None)
    if item is None or item.kind=="visual":
        raise source.AnswerError(404,_MISSING)
    if item.origin=="inline":
        if item.kind=="table":
            return item.payload[0],"application/json",{}
        path, expected, start, index=item.payload
        try:
            with open(path,"rb") as f:
                s=os.fstat(f.fileno())
                if (s.st_dev, s.st_ino)!=expected:
                    raise ValueError
                f.seek(start)
                row=json.loads(f.readline(MAX_LINE+1))
            media, encoded=list(_images(row))[index]
            if key("img",encoded)!=identity:
                raise ValueError
            data=base64.b64decode(encoded,validate=True)
            if len(data)>MAX_FILE or _image(data)!=media:
                raise ValueError
            return data,media,{}
        except (OSError, ValueError, IndexError, KeyError, TypeError) as err:
            raise source.AnswerError(404,_MISSING) from err
    root, rel, version=item.payload
    try:
        with _open(root,rel) as f:
            if _version(f)!=version:
                raise ValueError
            data=f.read(MAX_FILE+1)
            if len(data)!=version[2] or _version(f)!=version:
                raise ValueError
    except (OSError,ValueError) as err:
        raise source.AnswerError(404,_MISSING) from err
    ext=_ext(rel)
    if download:
        from urllib.parse import quote
        return data,"application/octet-stream",{"Content-Disposition":"attachment; filename*=UTF-8''"+quote(rel.name)}
    if item.kind=="table":
        return _table(data,ext),"application/json",{}
    if item.kind=="pdf":
        return _pdf(data,page)
    return data,_image(data),{}
