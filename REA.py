#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
REA — Reverse Engineering Anything
Standalone BOJ Notebook local judge.

Python 3.10+; standard library only.
Run: python REA.py
Self-test: python REA.py --self-test

Security: submitted code runs with your account permissions. A subprocess is
not a complete sandbox. Only run code you trust.
"""
from __future__ import annotations

import argparse
import ast
import math
import shutil
import hashlib
import json
import os
import queue
import re
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from tkinter import filedialog, messagebox, ttk
from typing import Optional
import webbrowser

APP = "REA"
FULL_NAME = "Reverse Engineering Anything"
VERSION = "0.2.0"
DEFAULTS = {"time_limit": 2.0, "memory_mb": 256, "output_mb": 16}
POLL = 1.0
STABLE = 0.8
MAX_NOTEBOOK = 32 * 1024 * 1024


def timestamp():
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")


def data_dir():
    base = (os.environ.get("LOCALAPPDATA") if os.name == "nt" else
            os.environ.get("XDG_DATA_HOME")) or str(Path.home() / ".local" / "share")
    p = Path(base) / "REA"
    p.mkdir(parents=True, exist_ok=True)
    return p


def digest(s):
    return hashlib.sha256(s.encode("utf-8", "replace")).hexdigest()


class Database:
    """SQLite persistence with automatic migrations from earlier REA builds."""
    def __init__(self):
        self.db = sqlite3.connect(data_dir() / "rea.sqlite3", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS problems(
              id TEXT PRIMARY KEY,title TEXT,url TEXT,path TEXT,code TEXT,hash TEXT,
              verdict TEXT DEFAULT '미채점',last_run TEXT DEFAULT '',cell_index INTEGER);
            CREATE TABLE IF NOT EXISTS cases(
              case_id INTEGER PRIMARY KEY AUTOINCREMENT,problem_id TEXT,name TEXT,
              input TEXT,expected TEXT);
            CREATE TABLE IF NOT EXISTS runs(
              run_id INTEGER PRIMARY KEY AUTOINCREMENT,problem_id TEXT,verdict TEXT,
              detail TEXT,elapsed REAL,created TEXT);
            CREATE TABLE IF NOT EXISTS case_runs(
              result_id INTEGER PRIMARY KEY AUTOINCREMENT,run_id INTEGER,
              case_id INTEGER,name TEXT,verdict TEXT,elapsed REAL,
              actual TEXT,expected TEXT);
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
            """)
            columns = {row["name"] for row in self.db.execute("PRAGMA table_info(problems)")}
            if "cell_index" not in columns:
                self.db.execute("ALTER TABLE problems ADD COLUMN cell_index INTEGER")
            self.db.commit()

    def setting(self, key, default):
        with self.lock:
            row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        if not row:
            return default
        try:
            return json.loads(row[0])
        except Exception:
            return default

    def set_setting(self, key, value):
        with self.lock:
            self.db.execute(
                "INSERT INTO settings(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value))
            )
            self.db.commit()

    def put_problem(self, p):
        with self.lock:
            self.db.execute("""INSERT INTO problems
                (id,title,url,path,code,hash,cell_index)
                VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET
                  title=excluded.title,url=excluded.url,path=excluded.path,
                  code=excluded.code,hash=excluded.hash,
                  cell_index=excluded.cell_index""",
                (p["id"],p["title"],p["url"],p["path"],p["code"],p["hash"],p.get("cell_index")))
            self.db.commit()

    def problems(self):
        with self.lock:
            return [dict(x) for x in self.db.execute(
                "SELECT * FROM problems ORDER BY CAST(id AS INTEGER),id")]

    def problem(self, pid):
        with self.lock:
            x = self.db.execute("SELECT * FROM problems WHERE id=?", (pid,)).fetchone()
            return dict(x) if x else None

    def update_code(self, pid, code, cell_index=None):
        with self.lock:
            self.db.execute(
                "UPDATE problems SET code=?,hash=?,cell_index=COALESCE(?,cell_index) WHERE id=?",
                (code,digest(code),cell_index,pid)
            )
            self.db.commit()

    def cases(self, pid):
        with self.lock:
            return [dict(x) for x in self.db.execute(
                "SELECT * FROM cases WHERE problem_id=? ORDER BY case_id",(pid,))]

    def add_case(self, pid, name, inp, expected):
        with self.lock:
            self.db.execute("DELETE FROM cases WHERE problem_id=? AND name=?", (pid,name))
            self.db.execute(
                "INSERT INTO cases(problem_id,name,input,expected) VALUES(?,?,?,?)",
                (pid,name,inp,expected)
            )
            self.db.commit()

    def delete_case(self, cid):
        with self.lock:
            self.db.execute("DELETE FROM cases WHERE case_id=?", (cid,))
            self.db.commit()

    def case_results(self, pid):
        with self.lock:
            row = self.db.execute(
                "SELECT MAX(run_id) AS run_id FROM runs WHERE problem_id=?", (pid,)
            ).fetchone()
            if not row or row["run_id"] is None:
                return []
            return [dict(x) for x in self.db.execute(
                "SELECT * FROM case_runs WHERE run_id=? ORDER BY result_id", (row["run_id"],)
            )]

    def record(self, pid, verdict, detail, elapsed, case_details=None):
        with self.lock:
            stamp = timestamp()
            cur = self.db.execute(
                "INSERT INTO runs(problem_id,verdict,detail,elapsed,created) VALUES(?,?,?,?,?)",
                (pid,verdict,detail,elapsed,stamp)
            )
            run_id = cur.lastrowid
            for row in case_details or []:
                self.db.execute("""INSERT INTO case_runs
                    (run_id,case_id,name,verdict,elapsed,actual,expected)
                    VALUES(?,?,?,?,?,?,?)""",
                    (run_id,row.get("case_id"),row.get("name",""),row.get("verdict",""),
                     float(row.get("elapsed",0)),row.get("actual",""),row.get("expected",""))
                )
            self.db.execute(
                "UPDATE problems SET verdict=?,last_run=? WHERE id=?",
                (verdict,stamp,pid)
            )
            self.db.commit()

    def history(self, pid):
        with self.lock:
            return [dict(x) for x in self.db.execute(
                "SELECT * FROM runs WHERE problem_id=? ORDER BY run_id DESC LIMIT 30",(pid,))]

    def close(self):
        with self.lock:
            self.db.close()

def _cell_source(cell):
    value = cell.get("source", "")
    return "".join(value) if isinstance(value, list) else str(value or "")


def _solution_cell(cells):
    """Return (cell index, source); prefer an explicit solution tag or section."""
    code_cells = [
        (i, _cell_source(cell))
        for i,cell in enumerate(cells)
        if isinstance(cell,dict) and cell.get("cell_type") == "code"
        and _cell_source(cell).strip()
    ]
    if not code_cells:
        return None, ""

    tagged = []
    for i,cell in enumerate(cells):
        if not isinstance(cell,dict) or cell.get("cell_type") != "code":
            continue
        tags = (cell.get("metadata") or {}).get("tags", [])
        if any("solution" in str(tag).lower() or "풀이" in str(tag) for tag in tags):
            if _cell_source(cell).strip():
                tagged.append((i,_cell_source(cell)))
    if tagged:
        return tagged[-1]

    for i,cell in enumerate(cells):
        if not isinstance(cell,dict) or cell.get("cell_type") != "markdown":
            continue
        text = _cell_source(cell)
        if re.search(r"(^|\n)\s*#{1,6}\s*(내\s*풀이|나의\s*풀이|solution)\b",text,re.I):
            for j in range(i+1,len(cells)):
                candidate = cells[j]
                if not isinstance(candidate,dict):
                    continue
                if candidate.get("cell_type") == "markdown" and re.match(
                    r"\s*#{1,6}\s+",_cell_source(candidate)
                ):
                    break
                if candidate.get("cell_type") == "code":
                    return j,_cell_source(candidate)

    return code_cells[-1]


def notebook_info(raw: bytes, path: str):
    if len(raw) > MAX_NOTEBOOK:
        raise ValueError(f"Notebook exceeds {MAX_NOTEBOOK // (1024*1024)} MiB")
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError,json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid notebook JSON: {exc}") from exc
    if not isinstance(doc,dict) or not isinstance(doc.get("cells"),list):
        raise ValueError("Invalid ipynb structure")

    meta = doc.get("metadata") or {}
    title,url = "", ""
    for cell in doc["cells"]:
        if not isinstance(cell,dict):
            continue
        text = _cell_source(cell)
        if cell.get("cell_type") == "markdown":
            if not title:
                for line in text.splitlines():
                    line = re.sub(r"^\s*#+\s*","",line).strip()
                    if line:
                        title = line[:200]
                        break
            match = re.search(r"https?://(?:www\.)?acmicpc\.net/problem/(\d+)",text)
            if match:
                url = f"https://www.acmicpc.net/problem/{match.group(1)}"

    problem_id = ""
    if isinstance(meta,dict):
        for key in ("problem_id","boj_id","problemId","id"):
            value = meta.get(key)
            if value is not None and re.fullmatch(r"\d{1,7}",str(value).strip()):
                problem_id = str(value).strip()
                break
    if not problem_id:
        match = re.search(r"^\s*#+\s*(\d{1,7})\s*[.:]", "\n".join(
            _cell_source(c) for c in doc["cells"][:5] if isinstance(c,dict)
        ))
        if match:
            problem_id = match.group(1)
    if not problem_id:
        match = re.search(r"(?:acmicpc\.net/problem/|BOJ[-_ ]?)(\d{1,7})",Path(path).name,re.I)
        if match:
            problem_id = match.group(1)
    if not problem_id:
        match = re.search(r"(?<!\d)(\d{1,7})(?=[ _\-\[\].])",Path(path).stem)
        if match:
            problem_id = match.group(1)
    if not problem_id:
        return None

    if not title:
        title = Path(path).stem
    title = re.sub(r"^\d{1,7}\s*[.:_-]\s*","",title).strip() or f"문제 {problem_id}"
    if not url:
        url = f"https://www.acmicpc.net/problem/{problem_id}"
    cell_index,solution = _solution_cell(doc["cells"])
    return {
        "id":problem_id,"title":title,"url":url,"path":str(path),
        "code":solution,"hash":digest(solution),"cell_index":cell_index,
    }


def scan(root: Path):
    if not root.exists() or not root.is_dir():
        raise ValueError(f"Not a folder: {root}")
    found_by_id, errors = {}, []
    for base,dirs,files in os.walk(root,followlinks=False):
        dirs[:] = [d for d in dirs if d not in {
            ".git","__pycache__",".ipynb_checkpoints",".venv","venv","node_modules"
        }]
        for name in files:
            if not name.lower().endswith(".ipynb"):
                continue
            path = Path(base)/name
            if path.is_symlink():
                continue
            try:
                item = notebook_info(path.read_bytes(),str(path))
                if not item:
                    errors.append((str(path),"문제 ID를 찾지 못함"))
                    continue
                try:
                    mtime = path.stat().st_mtime_ns
                except OSError:
                    mtime = 0
                score = (bool(item["code"].strip() and "여기에 풀이 코드를 작성" not in item["code"]),
                         mtime)
                item["_score"] = score
                previous = found_by_id.get(item["id"])
                if previous is None or score > previous["_score"]:
                    if previous is not None:
                        errors.append((str(path),f"문제 {item['id']} 중복: 더 완성된 풀이 파일로 선택"))
                    found_by_id[item["id"]] = item
                else:
                    errors.append((str(path),f"문제 {item['id']} 중복: 다른 파일을 대표로 선택"))
            except Exception as exc:
                errors.append((str(path),str(exc)))
    found = list(found_by_id.values())
    for item in found:
        item.pop("_score",None)
    found.sort(key=lambda p:(int(p["id"]),p["id"]))
    return found,errors


MAX_ZIP_TOTAL = 512 * 1024 * 1024
MAX_ZIP_FILES = 10000


def import_zip(path: Path):
    import tempfile as _tempfile
    dest = Path(_tempfile.mkdtemp(prefix="rea-import-",dir=str(data_dir()/"imports") if (data_dir()/"imports").exists() else None))
    if not (data_dir()/"imports").exists():
        dest = Path(_tempfile.mkdtemp(prefix="rea-import-"))
    errors,count,total = [],0,0
    with zipfile.ZipFile(path) as archive:
        members = [item for item in archive.infolist() if item.filename.lower().endswith(".ipynb")]
        if len(members) > MAX_ZIP_FILES:
            raise ValueError(f"ZIP contains more than {MAX_ZIP_FILES:,} notebooks")
        for item in members:
            try:
                name = item.filename.replace("\\","/")
                pure = PurePosixPath(name)
                if pure.is_absolute() or any(part in ("..","") for part in pure.parts):
                    raise ValueError("경로 이탈이 가능한 ZIP 항목")
                if re.match(r"^[A-Za-z]:",name):
                    raise ValueError("절대 경로 ZIP 항목")
                mode = (item.external_attr >> 16) & 0xFFFF
                if (mode & 0o170000) == 0o120000:
                    raise ValueError("심볼릭 링크 항목")
                if item.file_size > MAX_NOTEBOOK:
                    raise ValueError("Notebook exceeds 32 MiB")
                total += item.file_size
                if total > MAX_ZIP_TOTAL:
                    raise ValueError("ZIP의 압축 해제 총량이 512 MiB를 초과함")
                target = dest.joinpath(*pure.parts)
                target.parent.mkdir(parents=True,exist_ok=True)
                payload = archive.read(item)
                if len(payload) != item.file_size:
                    raise ValueError("ZIP 항목 크기 검증 실패")
                if target.exists():
                    target = target.with_name(target.stem+"_"+str(count)+target.suffix)
                target.write_bytes(payload)
                count += 1
            except Exception as exc:
                errors.append((item.filename,str(exc)))
    if count == 0 and not errors:
        errors.append((str(path),"ZIP 안에 ipynb 파일이 없음"))
    return dest,errors


def write_notebook_solution(problem, code):
    """Atomically save edited code into the selected notebook's solution cell."""
    path = Path(problem["path"])
    if not path.is_file():
        raise FileNotFoundError(f"Notebook not found: {path}")
    raw = path.read_bytes()
    if len(raw) > MAX_NOTEBOOK:
        raise ValueError("Notebook exceeds configured size limit")
    doc = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(doc,dict) or not isinstance(doc.get("cells"),list):
        raise ValueError("Invalid notebook structure")
    cells = doc["cells"]
    index = problem.get("cell_index")
    if not isinstance(index,int) or not (0 <= index < len(cells)) or cells[index].get("cell_type") != "code":
        index,old_source = _solution_cell(cells)
    if index is not None and cells[index].get("cell_type") == "code":
        cell = cells[index]
        cell["source"] = code
        cell["outputs"] = []
        cell["execution_count"] = None
        metadata = cell.setdefault("metadata",{})
        tags = metadata.setdefault("tags",[])
        if "rea-solution" not in tags:
            tags.append("rea-solution")
    else:
        insert_at = len(cells)
        for i,cell in enumerate(cells):
            if cell.get("cell_type") == "markdown" and re.search(r"내\s*풀이",_cell_source(cell)):
                insert_at = i+1
                break
        cell = {
            "cell_type":"code","execution_count":None,
            "metadata":{"tags":["rea-solution"]},"outputs":[],"source":code
        }
        cells.insert(insert_at,cell)
        index = insert_at

    payload = json.dumps(doc,ensure_ascii=False,indent=2)+"\n"
    temp = path.with_name(path.name+".rea-tmp")
    try:
        temp.write_text(payload,encoding="utf-8",newline="\n")
        os.replace(temp,path)
    finally:
        try:
            if temp.exists():
                temp.unlink()
        except OSError:
            pass
    return index


def git_publish_notebook(path: Path, problem_id: str):
    """Commit and push only this notebook using the user's configured Git credentials."""
    git = shutil.which("git")
    if not git:
        raise RuntimeError("Git이 설치되어 있지 않아 원격 반영을 할 수 없음")
    path = path.resolve()

    def call(args,timeout=30):
        result = subprocess.run([git,"-C",str(path.parent),*args],capture_output=True,
                                text=True,encoding="utf-8",errors="replace",timeout=timeout)
        if result.returncode:
            message = (result.stderr or result.stdout or "git 명령 실패").strip()
            raise RuntimeError(message[-1800:])
        return result.stdout.strip()

    root = Path(call(["rev-parse","--show-toplevel"])).resolve()
    try:
        relative = path.relative_to(root).as_posix()
    except ValueError:
        raise RuntimeError("노트북이 Git 저장소 내부에 있지 않음")
    branch = call(["branch","--show-current"])
    if not branch:
        raise RuntimeError("detached HEAD 상태라 브랜치에 반영할 수 없음")
    call(["remote","get-url","origin"])
    call(["add","--",relative])
    staged = subprocess.run([git,"-C",str(root),"diff","--cached","--quiet","--",relative])
    if staged.returncode == 0:
        return "원격 반영할 변경 사항이 없음"
    if staged.returncode not in (0,1):
        raise RuntimeError("Git stage 상태 확인 실패")
    message = f"REA: save BOJ {problem_id} notebook"
    call(["-c","core.quotepath=false","commit","-m",message,"--",relative],timeout=60)
    try:
        call(["push","-u","origin",branch],timeout=90)
    except Exception as exc:
        raise RuntimeError(f"로컬 커밋은 완료됐지만 push 실패. 강제 덮어쓰기는 하지 않았어. {exc}") from exc
    return f"GitHub 반영 완료: {branch}"


def _limits(memory_mb, time_limit, output_mb):
    import resource
    memory = int(memory_mb)*1024*1024
    output = int(output_mb)*1024*1024
    cpu = max(1,math.ceil(float(time_limit)))
    resource.setrlimit(resource.RLIMIT_AS,(memory,memory))
    resource.setrlimit(resource.RLIMIT_CPU,(cpu,cpu+1))
    resource.setrlimit(resource.RLIMIT_FSIZE,(output,output))


def _windows_job_limit(process, memory_mb):
    """Apply a per-process memory cap and kill descendants when the job closes."""
    import ctypes
    from ctypes import wintypes

    size_t = ctypes.c_size_t
    ulong_ptr = ctypes.c_size_t

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [(name,ctypes.c_ulonglong) for name in (
            "ReadOperationCount","WriteOperationCount","OtherOperationCount",
            "ReadTransferCount","WriteTransferCount","OtherTransferCount"
        )]

    class BASIC_LIMIT(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit",ctypes.c_longlong),
            ("PerJobUserTimeLimit",ctypes.c_longlong),
            ("LimitFlags",wintypes.DWORD),
            ("MinimumWorkingSetSize",size_t),
            ("MaximumWorkingSetSize",size_t),
            ("ActiveProcessLimit",wintypes.DWORD),
            ("Affinity",ulong_ptr),
            ("PriorityClass",wintypes.DWORD),
            ("SchedulingClass",wintypes.DWORD),
        ]

    class EXTENDED_LIMIT(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation",BASIC_LIMIT),
            ("IoInfo",IO_COUNTERS),
            ("ProcessMemoryLimit",size_t),
            ("JobMemoryLimit",size_t),
            ("PeakProcessMemoryUsed",size_t),
            ("PeakJobMemoryUsed",size_t),
        ]

    kernel32 = ctypes.WinDLL("kernel32",use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    job = kernel32.CreateJobObjectW(None,None)
    if not job:
        raise OSError(ctypes.get_last_error(),"CreateJobObjectW failed")
    info = EXTENDED_LIMIT()
    info.BasicLimitInformation.LimitFlags = 0x00000100 | 0x00002000
    info.ProcessMemoryLimit = int(memory_mb)*1024*1024
    if not kernel32.SetInformationJobObject(job,9,ctypes.byref(info),ctypes.sizeof(info)):
        error = ctypes.get_last_error()
        kernel32.CloseHandle(job)
        raise OSError(error,"SetInformationJobObject failed")
    if not kernel32.AssignProcessToJobObject(job,wintypes.HANDLE(int(process._handle))):
        error = ctypes.get_last_error()
        kernel32.CloseHandle(job)
        raise OSError(error,"AssignProcessToJobObject failed")
    return job,kernel32


def _kill_process(process, job=None, kernel32=None):
    if os.name == "nt":
        if job and kernel32:
            kernel32.TerminateJobObject(job,1)
        else:
            process.kill()
    else:
        try:
            os.killpg(process.pid,signal.SIGKILL)
        except ProcessLookupError:
            pass


def execute(code, stdin, time_limit, memory_mb, output_mb):
    try:
        ast.parse(code)
    except SyntaxError as exc:
        return "CE",f"{exc.msg} (line {exc.lineno})",0.0,None
    if not math.isfinite(float(time_limit)) or float(time_limit) <= 0:
        return "JE","시간 제한 설정이 올바르지 않음",0.0,None
    if int(memory_mb) < 32 or int(output_mb) < 1:
        return "JE","메모리/출력 제한은 메모리 32 MiB, 출력 1 MiB 이상이어야 함",0.0,None

    with tempfile.TemporaryDirectory(prefix="rea-") as work:
        root = Path(work)
        script,inp = root/"main.py",root/"input.txt"
        script.write_text(code,encoding="utf-8")
        inp.write_text(stdin,encoding="utf-8")
        env = {
            "PYTHONIOENCODING":"utf-8",
            "PATH":os.environ.get("PATH",""),
            "SYSTEMROOT":os.environ.get("SYSTEMROOT",""),
            "WINDIR":os.environ.get("WINDIR",""),
            "TMP":work,"TEMP":work,
        }
        if not env["SYSTEMROOT"]:
            env.pop("SYSTEMROOT")
        if not env["WINDIR"]:
            env.pop("WINDIR")
        started = time.monotonic()
        process,job,kernel32 = None,None,None
        verdict = None
        try:
            with inp.open("rb") as stdin_file, (root/"stdout.bin").open("wb") as stdout_file, (root/"stderr.bin").open("wb") as stderr_file:
                kwargs = {}
                if os.name == "nt":
                    kwargs["creationflags"] = getattr(subprocess,"CREATE_NEW_PROCESS_GROUP",0)
                else:
                    kwargs["preexec_fn"] = lambda:_limits(memory_mb,time_limit,output_mb)
                    kwargs["start_new_session"] = True
                process = subprocess.Popen(
                    [sys.executable,"-I",str(script)],stdin=stdin_file,
                    stdout=stdout_file,stderr=stderr_file,cwd=work,env=env,**kwargs
                )
                if os.name == "nt":
                    job,kernel32 = _windows_job_limit(process,memory_mb)

                deadline = started + float(time_limit)
                max_output = int(output_mb)*1024*1024
                while process.poll() is None:
                    try:
                        out_size = os.fstat(stdout_file.fileno()).st_size
                        err_size = os.fstat(stderr_file.fileno()).st_size
                    except OSError:
                        out_size,err_size = 0,0
                    if out_size > max_output:
                        verdict = "OLE"
                        break
                    if err_size > 2*1024*1024:
                        verdict = "OLE"
                        break
                    if time.monotonic() > deadline:
                        verdict = "TLE"
                        break
                    time.sleep(0.01)

                if verdict:
                    _kill_process(process,job,kernel32)
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=2)

                elapsed = time.monotonic()-started
                stdout_file.flush()
                stderr_file.flush()
                out_size = os.fstat(stdout_file.fileno()).st_size
                err_size = os.fstat(stderr_file.fileno()).st_size
                if verdict:
                    detail = "출력 제한 초과" if verdict == "OLE" else "시간 제한 초과"
                    return verdict,detail,elapsed,None
                if out_size > max_output or err_size > 2*1024*1024:
                    return "OLE","출력 제한 초과",elapsed,None
                stdout_file.seek(0)
                actual = stdout_file.read(max_output+1).decode("utf-8",errors="replace")
                stderr_file.seek(0)
                stderr = stderr_file.read(4000).decode("utf-8",errors="replace")
                code_rc = process.returncode
                if code_rc:
                    if "MemoryError" in stderr:
                        return "MLE",stderr,elapsed,None
                    if os.name == "nt" and (int(code_rc)&0xFFFFFFFF) in (0xC0000017,0xC000012D):
                        return "MLE",stderr or "Windows Job Object memory limit exceeded",elapsed,None
                    if os.name != "nt" and code_rc == -getattr(signal,"SIGKILL",9):
                        return "MLE",stderr or "process killed by memory limit",elapsed,None
                    return "RE",stderr or f"exit code {code_rc}",elapsed,None
                return "OK",actual,elapsed,None
        except Exception as exc:
            if process is not None and process.poll() is None:
                try:
                    _kill_process(process,job,kernel32)
                    process.wait(timeout=2)
                except Exception:
                    pass
            return "JE",f"{type(exc).__name__}: {exc}",time.monotonic()-started,None
        finally:
            if job and kernel32:
                kernel32.CloseHandle(job)


def judge(code, cases, time_limit, memory_mb, output_mb, strict=False):
    if not code.strip():
        return "CE","풀이 코드가 비어 있음",0.0,[]
    if not cases:
        return "NO_TEST_DATA","등록된 테스트 케이스가 없음",0.0,[]
    details,total,overall = [],0.0,"AC"
    for index,case in enumerate(cases,1):
        verdict,actual,elapsed,_ = execute(
            code,case["input"],time_limit,memory_mb,output_mb
        )
        total += elapsed
        if verdict == "OK":
            passed = actual == case["expected"] if strict else actual.split() == case["expected"].split()
            case_verdict = "AC" if passed else "WA"
        else:
            case_verdict = verdict
        details.append({
            "case_id":case.get("case_id"),"name":case.get("name",f"Case {index}"),
            "verdict":case_verdict,"elapsed":elapsed,
            "actual":actual if isinstance(actual,str) else str(actual),
            "expected":case.get("expected",""),
        })
        if case_verdict != "AC" and overall == "AC":
            overall = case_verdict
    if overall == "AC":
        detail = f"{len(cases)}개 테스트 케이스 통과"
    else:
        failed = next((i for i,row in enumerate(details,1) if row["verdict"] != "AC"),1)
        detail = f"{failed}번째 테스트 케이스: {details[failed-1]['verdict']}"
    return overall,detail,total,details


class Watcher(threading.Thread):
    def __init__(self, root, events, stop):
        super().__init__(daemon=True)
        self.root,self.events,self.stop=root,events,stop
        self.seen={}
    def run(self):
        pending={}
        while not self.stop.is_set():
            current={}
            for base,dirs,files in os.walk(self.root):
                dirs[:] = [d for d in dirs if d not in {".git","__pycache__",".ipynb_checkpoints"}]
                for name in files:
                    if name.lower().endswith(".ipynb"):
                        p=Path(base)/name
                        try:
                            st=p.stat(); current[str(p)]=(st.st_size,st.st_mtime_ns)
                        except OSError: pass
            now=time.monotonic()
            for p,sig in current.items():
                if self.seen.get(p)!=sig:
                    pending[p]=(now,sig)
            for p,(when,sig) in list(pending.items()):
                if now-when>=STABLE and current.get(p)==sig:
                    try:
                        item=notebook_info(Path(p).read_bytes(),p)
                        if item: self.events.put(("changed",item))
                    except Exception as e: self.events.put(("watch_error",str(e)))
                    self.seen[p]=sig; pending.pop(p,None)
            self.stop.wait(POLL)


def self_test():
    cases=[
      ("A+B AC","a,b=map(int,input().split());print(a+b)","2 3\n","5\n","AC"),
      ("A+B WA","a,b=map(int,input().split());print(a-b)","2 3\n","5\n","WA"),
      ("syntax CE","def x(:\n pass","","","CE"),
      ("runtime RE","raise ValueError('x')","","","RE"),
      ("loop TLE","while True: pass","","","TLE")]
    ok=True
    for name,code,inp,expected,want in cases:
        got=judge(code,[{"name":"test","input":inp,"expected":expected}],.35,256,1)[0]
        passed=got==want; ok &= passed
        print(("PASS" if passed else "FAIL"),name,"expected",want,"got",got)
    got=judge("print(1)",[],1,256,1)[0]
    passed=got=="NO_TEST_DATA"; ok &= passed
    print(("PASS" if passed else "FAIL"),"no test data",got)
    return ok


class REAWindow:
    def __init__(self):
        self.db=Database()
        self.root=tk.Tk()
        self.root.title(f"{APP} — {FULL_NAME}")
        self.root.geometry("1180x760")
        self.root.minsize(900,580)
        self.events=queue.Queue()
        self.stop=threading.Event()
        self.watcher=None
        self.root_path=None
        self.selected=None
        self.auto=tk.BooleanVar(value=self.db.setting("auto",True))
        self.strict=tk.BooleanVar(value=self.db.setting("strict",False))
        self._build()
        self.refresh()
        self.root.after(150,self.process_events)
        self.root.protocol("WM_DELETE_WINDOW",self.close)

    def _build(self):
        top=ttk.Frame(self.root,padding=10); top.pack(fill="x")
        ttk.Label(top,text="REA",font=("Segoe UI",22,"bold")).pack(side="left")
        ttk.Label(top,text=f"{FULL_NAME} · BOJ Notebook Local Judge").pack(side="left",padx=12)
        ttk.Button(top,text="폴더 불러오기",command=self.load_folder).pack(side="right",padx=3)
        ttk.Button(top,text="ZIP 불러오기",command=self.load_zip).pack(side="right",padx=3)
        pan=ttk.Panedwindow(self.root,orient="horizontal"); pan.pack(fill="both",expand=True,padx=10,pady=5)
        left=ttk.Frame(pan,padding=5); right=ttk.Frame(pan,padding=8)
        pan.add(left,weight=1); pan.add(right,weight=3)
        self.query=tk.StringVar()
        ttk.Label(left,text="문제 검색").pack(anchor="w")
        ent=ttk.Entry(left,textvariable=self.query); ent.pack(fill="x",pady=4)
        self.query.trace_add("write",lambda *_:self.refresh())
        self.tree=ttk.Treeview(left,columns=("id","title","verdict"),show="headings")
        for col,label,width in (("id","ID",65),("title","제목",220),("verdict","판정",85)):
            self.tree.heading(col,text=label); self.tree.column(col,width=width)
        self.tree.pack(fill="both",expand=True); self.tree.bind("<<TreeviewSelect>>",self.select)
        ttk.Label(right,text="문제 상세",font=("Segoe UI",15,"bold")).pack(anchor="w")
        self.meta=tk.StringVar(value="Notebook 폴더 또는 ZIP을 불러와.")
        ttk.Label(right,textvariable=self.meta,wraplength=760).pack(anchor="w",pady=5)
        bar=ttk.Frame(right); bar.pack(fill="x",pady=5)
        self.result=tk.StringVar(value="대기 중")
        ttk.Label(bar,textvariable=self.result,font=("Segoe UI",11,"bold")).pack(side="left")
        self.actions=ttk.Frame(right); self.actions.pack(fill="x")
        self.tabs=ttk.Notebook(right); self.tabs.pack(fill="both",expand=True,pady=5)
        f1=ttk.Frame(self.tabs); f2=ttk.Frame(self.tabs); f3=ttk.Frame(self.tabs)
        self.tabs.add(f1,text="풀이 코드"); self.tabs.add(f2,text="테스트 케이스"); self.tabs.add(f3,text="채점 기록")
        self.code=tk.Text(f1,wrap="none",font=("Consolas",10)); self.code.pack(fill="both",expand=True)
        self.testtree=ttk.Treeview(f2,columns=("name",),show="headings"); self.testtree.heading("name",text="테스트")
        self.testtree.pack(fill="both",expand=True,pady=4)
        tb=ttk.Frame(f2); tb.pack(fill="x")
        ttk.Button(tb,text="직접 추가",command=self.add_case).pack(side="left")
        ttk.Button(tb,text=".in/.out 가져오기",command=self.import_case).pack(side="left",padx=5)
        ttk.Button(tb,text="선택 삭제",command=self.delete_case).pack(side="left")
        self.history=tk.Text(f3,state="disabled",wrap="word"); self.history.pack(fill="both",expand=True)
        bottom=ttk.Frame(self.root,padding=8); bottom.pack(fill="x")
        self.status=tk.StringVar(value="준비")
        ttk.Label(bottom,textvariable=self.status).pack(side="left")
        ttk.Checkbutton(bottom,text="자동 채점",variable=self.auto,command=lambda:self.db.set_setting("auto",self.auto.get())).pack(side="right")
        ttk.Checkbutton(bottom,text="엄격 비교",variable=self.strict,command=lambda:self.db.set_setting("strict",self.strict.get())).pack(side="right",padx=10)

    def refresh(self):
        q=self.query.get().lower().strip()
        for x in self.tree.get_children(): self.tree.delete(x)
        for p in self.db.problems():
            if q and q not in (p["id"]+" "+p["title"]).lower(): continue
            self.tree.insert("","end",iid=p["id"],values=(p["id"],p["title"],p["verdict"]))

    def select(self,event=None):
        sel=self.tree.selection()
        if not sel:return
        self.selected=sel[0]; p=self.db.problem(self.selected)
        if not p:return
        self.meta.set(f'{p["id"]} · {p["title"]}\n{p["url"]}\n{p["path"]}\n마지막 채점: {p["last_run"] or "-"}')
        self.code.delete("1.0","end"); self.code.insert("1.0",p["code"])
        self.result.set("현재 판정: "+p["verdict"])
        for w in self.actions.winfo_children():w.destroy()
        ttk.Button(self.actions,text="채점 실행",command=self.grade).pack(side="left",padx=2)
        ttk.Button(self.actions,text="BOJ 열기",command=lambda:webbrowser.open(p["url"])).pack(side="left",padx=2)
        ttk.Button(self.actions,text="제한값",command=self.limits).pack(side="left",padx=2)
        self.refresh_cases(); self.refresh_history()

    def refresh_cases(self):
        for x in self.testtree.get_children():self.testtree.delete(x)
        for c in self.db.cases(self.selected):self.testtree.insert("","end",iid=str(c["case_id"]),values=(c["name"],))

    def refresh_history(self):
        self.history.configure(state="normal"); self.history.delete("1.0","end")
        for h in self.db.history(self.selected):
            self.history.insert("end",f'{h["created"]}  {h["verdict"]}  {h["elapsed"]:.3f}s\n{h["detail"]}\n\n')
        self.history.configure(state="disabled")

    def add_case(self):
        if not self.selected:return
        win=tk.Toplevel(self.root); win.title("테스트 케이스 추가"); win.geometry("720x520")
        frm=ttk.Frame(win,padding=10); frm.pack(fill="both",expand=True)
        name=ttk.Entry(frm); name.insert(0,f"Test {len(self.db.cases(self.selected))+1}"); name.pack(fill="x")
        panes=ttk.Panedwindow(frm,orient="horizontal"); panes.pack(fill="both",expand=True,pady=8)
        a,b=ttk.Frame(panes),ttk.Frame(panes); panes.add(a);panes.add(b)
        ttk.Label(a,text="표준 입력").pack(anchor="w"); ttk.Label(b,text="예상 출력").pack(anchor="w")
        inp,out=tk.Text(a),tk.Text(b); inp.pack(fill="both",expand=True);out.pack(fill="both",expand=True)
        def save():
            self.db.add_case(self.selected,name.get().strip() or "Test",inp.get("1.0","end-1c"),out.get("1.0","end-1c"))
            self.refresh_cases();win.destroy()
        ttk.Button(frm,text="등록",command=save).pack(anchor="e")

    def import_case(self):
        if not self.selected:return
        a=filedialog.askopenfilename(filetypes=[("Input","*.in"),("All","*.*")])
        if not a:return
        b=filedialog.askopenfilename(filetypes=[("Output","*.out"),("All","*.*")])
        if not b:return
        try:
            self.db.add_case(self.selected,Path(a).name,Path(a).read_text(encoding="utf-8"),Path(b).read_text(encoding="utf-8"))
            self.refresh_cases()
        except Exception as e:messagebox.showerror("파일 오류",str(e))

    def delete_case(self):
        if not self.selected:return
        sel=self.testtree.selection()
        if sel:
            self.db.delete_case(int(sel[0]));self.refresh_cases()

    def limits(self):
        if not self.selected:return
        win=tk.Toplevel(self.root);win.title("문제별 제한값")
        fields=(("시간 제한(초)","time",2.0),("메모리 제한(MB)","memory",256),("출력 제한(MB)","output",16))
        entries={}
        for label,key,default in fields:
            row=ttk.Frame(win,padding=7);row.pack(fill="x")
            ttk.Label(row,text=label,width=20).pack(side="left")
            e=ttk.Entry(row);e.insert(0,str(self.db.setting(f"{self.selected}:{key}",default)));e.pack(side="left",fill="x",expand=True);entries[key]=e
        def save():
            try:
                vals={k:float(e.get()) for k,e in entries.items()}
                if min(vals.values())<=0:raise ValueError("제한값은 0보다 커야 해.")
                for k,v in vals.items():self.db.set_setting(f"{self.selected}:{k}",v)
                win.destroy()
            except Exception as e:messagebox.showerror("입력 오류",str(e))
        ttk.Button(win,text="저장",command=save).pack(pady=8)

    def grade(self, pid=None, code=None):
        pid=pid or self.selected
        if not pid:return
        p=self.db.problem(pid)
        code=code if code is not None else self.code.get("1.0","end-1c")
        cases=self.db.cases(pid)
        tl=float(self.db.setting(f"{pid}:time",2))
        mm=int(self.db.setting(f"{pid}:memory",256))
        om=int(self.db.setting(f"{pid}:output",16))
        strict=self.strict.get()
        self.status.set(f"{pid} 채점 중...")
        def worker():
            result=judge(code,cases,tl,mm,om,strict)
            self.events.put(("graded",(pid,result,code)))
        threading.Thread(target=worker,daemon=True).start()

    def load_folder(self):
        path=filedialog.askdirectory(title="BOJ Notebook 폴더 선택")
        if not path:return
        self.load_path(Path(path))

    def load_zip(self):
        path=filedialog.askopenfilename(filetypes=[("ZIP","*.zip")])
        if not path:return
        def worker():
            try:
                dest,errors=import_zip(Path(path)); found,scan_errors=scan(dest)
                self.events.put(("scan",(found,errors+scan_errors,dest)))
            except Exception as e:self.events.put(("fatal",str(e)))
        self.status.set("ZIP 탐색 중...");threading.Thread(target=worker,daemon=True).start()

    def load_path(self,path):
        self.status.set("Notebook 탐색 중...")
        def worker():
            found,errors=scan(path);self.events.put(("scan",(found,errors,path)))
        threading.Thread(target=worker,daemon=True).start()

    def start_watch(self,path):
        if self.watcher:self.stop.set()
        self.stop.clear();self.watcher=Watcher(path,self.events,self.stop);self.watcher.start()

    def process_events(self):
        try:
            while True:
                kind,data=self.events.get_nowait()
                if kind=="scan":
                    found,errors,path=data
                    for p in found:self.db.put_problem(p)
                    self.start_watch(path);self.refresh()
                    self.status.set(f"불러오기 완료: {len(found)}개 · 오류 {len(errors)}개 · 감시 중")
                    if errors:
                        messagebox.showwarning("일부 파일 건너뜀",f"{len(errors)}개 파일 오류\n"+"\n".join(f"{p}: {e}" for p,e in errors[:10]))
                elif kind=="changed":
                    p=data;old=self.db.problem(p["id"])
                    if old and old["hash"]!=p["hash"]:
                        self.db.update_code(p["id"],p["code"]);self.refresh()
                        if self.selected==p["id"]:
                            self.code.delete("1.0","end");self.code.insert("1.0",p["code"])
                        self.status.set(f'{p["id"]} 변경 감지')
                        if self.auto.get():self.grade(p["id"],p["code"])
                    elif not old:self.db.put_problem(p);self.refresh()
                elif kind=="graded":
                    pid,(v,detail,elapsed,rows),code=data
                    self.db.update_code(pid,code);self.db.record(pid,v,detail,elapsed);self.refresh()
                    if self.selected==pid:
                        self.result.set(f"{v} · {detail} · {elapsed:.3f}s")
                        self.refresh_history()
                    self.status.set(f"{pid}: {v}")
                elif kind=="watch_error":self.status.set("감시 오류: "+str(data))
                elif kind=="fatal":messagebox.showerror("오류",data);self.status.set("오류")
        except queue.Empty:pass
        self.root.after(150,self.process_events)

    def close(self):
        self.stop.set();self.db.close();self.root.destroy()

    def run(self):
        self.root.mainloop()


def main():
    parser=argparse.ArgumentParser(description=f"{APP} — {FULL_NAME}")
    parser.add_argument("--self-test",action="store_true")
    args=parser.parse_args()
    if args.self_test:
        raise SystemExit(0 if self_test() else 1)
    try:REAWindow().run()
    except tk.TclError as e:
        print("Tkinter GUI를 시작할 수 없어:",e,file=sys.stderr);raise SystemExit(2)


if __name__=="__main__":
    main()
