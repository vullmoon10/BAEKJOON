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
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Optional
import webbrowser

APP = "REA"
FULL_NAME = "Reverse Engineering Anything"
VERSION = "0.1.0"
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
    def __init__(self):
        self.db = sqlite3.connect(data_dir() / "rea.sqlite3", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS problems(
          id TEXT PRIMARY KEY,title TEXT,url TEXT,path TEXT,code TEXT,hash TEXT,
          verdict TEXT DEFAULT '미채점',last_run TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS cases(
          case_id INTEGER PRIMARY KEY AUTOINCREMENT,problem_id TEXT,name TEXT,
          input TEXT,expected TEXT);
        CREATE TABLE IF NOT EXISTS runs(
          run_id INTEGER PRIMARY KEY AUTOINCREMENT,problem_id TEXT,verdict TEXT,
          detail TEXT,elapsed REAL,created TEXT);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
        """)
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
            self.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                            (key, json.dumps(value)))
            self.db.commit()

    def put_problem(self, p):
        with self.lock:
            self.db.execute("""INSERT INTO problems(id,title,url,path,code,hash)
            VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
            title=excluded.title,url=excluded.url,path=excluded.path,
            code=excluded.code,hash=excluded.hash""",
            (p["id"],p["title"],p["url"],p["path"],p["code"],p["hash"]))
            self.db.commit()

    def problems(self):
        with self.lock:
            return [dict(x) for x in self.db.execute("SELECT * FROM problems ORDER BY CAST(id AS INTEGER),id")]

    def problem(self, pid):
        with self.lock:
            x = self.db.execute("SELECT * FROM problems WHERE id=?", (pid,)).fetchone()
            return dict(x) if x else None

    def update_code(self, pid, code):
        with self.lock:
            self.db.execute("UPDATE problems SET code=?,hash=? WHERE id=?", (code,digest(code),pid))
            self.db.commit()

    def cases(self, pid):
        with self.lock:
            return [dict(x) for x in self.db.execute("SELECT * FROM cases WHERE problem_id=? ORDER BY case_id",(pid,))]

    def add_case(self, pid, name, inp, expected):
        with self.lock:
            self.db.execute("INSERT INTO cases(problem_id,name,input,expected) VALUES(?,?,?,?)",
                            (pid,name,inp,expected))
            self.db.commit()

    def delete_case(self, cid):
        with self.lock:
            self.db.execute("DELETE FROM cases WHERE case_id=?", (cid,))
            self.db.commit()

    def record(self, pid, verdict, detail, elapsed):
        with self.lock:
            stamp = timestamp()
            self.db.execute("INSERT INTO runs(problem_id,verdict,detail,elapsed,created) VALUES(?,?,?,?,?)",
                            (pid,verdict,detail,elapsed,stamp))
            self.db.execute("UPDATE problems SET verdict=?,last_run=? WHERE id=?", (verdict,stamp,pid))
            self.db.commit()

    def history(self, pid):
        with self.lock:
            return [dict(x) for x in self.db.execute(
                "SELECT * FROM runs WHERE problem_id=? ORDER BY run_id DESC LIMIT 30",(pid,))]

    def close(self):
        self.db.close()


def notebook_info(raw: bytes, path: str):
    if len(raw) > MAX_NOTEBOOK:
        raise ValueError("Notebook exceeds 32 MiB")
    doc = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(doc, dict) or not isinstance(doc.get("cells"), list):
        raise ValueError("Invalid ipynb structure")
    meta = doc.get("metadata") or {}
    title, url, code, tagged = "", "", [], []
    for i, cell in enumerate(doc["cells"]):
        if not isinstance(cell, dict):
            continue
        src = cell.get("source", "")
        src = "".join(src) if isinstance(src, list) else str(src)
        if cell.get("cell_type") == "markdown":
            if not title:
                for line in src.splitlines():
                    line = re.sub(r"^\s*#+\s*", "", line).strip()
                    if line:
                        title = line[:200]
                        break
            m = re.search(r"https?://(?:www\.)?acmicpc\.net/problem/\d+", src)
            if m:
                url = m.group(0)
        elif cell.get("cell_type") == "code" and src.strip():
            code.append((i, src))
            tags = (cell.get("metadata") or {}).get("tags", [])
            if any("solution" in str(t).lower() or "풀이" in str(t) for t in tags):
                tagged.append((i, src))
    if not title:
        title = Path(path).stem
    candidates = []
    if isinstance(meta, dict):
        for key in ("problem_id", "boj_id", "problemId", "id"):
            if meta.get(key) is not None:
                candidates.append(str(meta[key]))
    pid = next((x for x in candidates if re.fullmatch(r"\d{1,7}", x)), "")
    search = path + " " + title
    m = re.search(r"(?:acmicpc\.net/problem/|BOJ[-_ ]?)(\d{1,7})", search, re.I)
    if not pid and m:
        pid = m.group(1)
    if not pid:
        m = re.search(r"(?<!\d)(\d{1,7})(?=[ _\-\[\].])", Path(path).name)
        if m:
            pid = m.group(1)
    if not pid:
        blob = json.dumps(meta, ensure_ascii=False)
        m = re.search(r"acmicpc\.net/problem/(\d+)", blob)
        if m:
            pid = m.group(1)
    if not pid:
        return None
    if not url:
        url = f"https://www.acmicpc.net/problem/{pid}"
    # Prefer tagged solution cell; otherwise use the final non-empty code cell.
    solution = (tagged[-1][1] if tagged else (code[-1][1] if code else ""))
    return {"id":pid,"title":title,"url":url,"path":path,
            "code":solution,"hash":digest(solution)}


def scan(root: Path):
    found, errors = [], []
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in {".git","__pycache__",".ipynb_checkpoints"}]
        for name in files:
            if not name.lower().endswith(".ipynb"):
                continue
            path = Path(base) / name
            try:
                p = notebook_info(path.read_bytes(), str(path))
                if p:
                    found.append(p)
                else:
                    errors.append((str(path), "문제 ID를 찾지 못함"))
            except Exception as e:
                errors.append((str(path), str(e)))
    return found, errors


def import_zip(path: Path):
    dest = data_dir() / "imports" / (path.stem + "_" + str(int(time.time())))
    dest.mkdir(parents=True, exist_ok=True)
    errors, count = [], 0
    with zipfile.ZipFile(path) as z:
        members = [x for x in z.infolist() if x.filename.lower().endswith(".ipynb")]
        if len(members) > 10000:
            raise ValueError("ZIP contains more than 10,000 notebooks")
        for item in members:
            try:
                if item.file_size > MAX_NOTEBOOK:
                    raise ValueError("Notebook exceeds 32 MiB")
                parts = [x for x in Path(item.filename.replace("\\","/")).parts if x not in ("", ".", "..", "/")]
                if not parts:
                    continue
                target = dest.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    target = target.with_name(target.stem + f"_{count}" + target.suffix)
                target.write_bytes(z.read(item))
                count += 1
            except Exception as e:
                errors.append((item.filename, str(e)))
    return dest, errors


def _limits(memory_mb):
    try:
        import resource
        n = int(memory_mb) * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (n,n))
        resource.setrlimit(resource.RLIMIT_FSIZE, (64*1024*1024,64*1024*1024))
    except Exception:
        pass


def execute(code, stdin, time_limit, memory_mb, output_mb):
    try:
        ast.parse(code)
    except SyntaxError as e:
        return "CE", f"{e.msg} (line {e.lineno})", 0.0, None
    with tempfile.TemporaryDirectory(prefix="rea_") as tmp:
        root = Path(tmp)
        script, inp, out, err = [root / n for n in ("main.py","input.txt","output.txt","error.txt")]
        script.write_text(code, encoding="utf-8")
        inp.write_text(stdin, encoding="utf-8")
        start = time.monotonic()
        proc = None
        try:
            with inp.open("rb") as fi, out.open("wb") as fo, err.open("wb") as fe:
                kwargs = {}
                if os.name == "posix":
                    kwargs.update(preexec_fn=lambda: _limits(memory_mb), start_new_session=True)
                proc = subprocess.Popen([sys.executable,"-I",str(script)], stdin=fi,stdout=fo,stderr=fe,
                                         cwd=tmp,env={"PYTHONIOENCODING":"utf-8"},**kwargs)
                verdict = None
                deadline = start + max(.05,float(time_limit))
                while proc.poll() is None:
                    try:
                        size = out.stat().st_size
                    except OSError:
                        size = 0
                    if size > int(output_mb)*1024*1024:
                        verdict = "OLE"
                        break
                    if time.monotonic() > deadline:
                        verdict = "TLE"
                        break
                    time.sleep(.01)
                if verdict:
                    try:
                        if os.name == "posix":
                            os.killpg(proc.pid, signal.SIGKILL)
                        else:
                            proc.kill()
                    except Exception:
                        try: proc.kill()
                        except Exception: pass
                    proc.wait(timeout=2)
                elapsed = time.monotonic()-start
                if verdict:
                    return verdict, "출력 제한 초과" if verdict=="OLE" else "시간 제한 초과", elapsed, None
                if out.stat().st_size > int(output_mb)*1024*1024:
                    return "OLE","출력 제한 초과",elapsed,None
                stderr = err.read_text(encoding="utf-8",errors="replace")[:4000]
                if proc.returncode:
                    if "MemoryError" in stderr:
                        return "MLE",stderr,elapsed,None
                    return "RE",stderr or f"exit code {proc.returncode}",elapsed,None
                return "OK",out.read_text(encoding="utf-8",errors="replace"),elapsed,None
        except Exception as e:
            if proc:
                try: proc.kill()
                except Exception: pass
            return "JE",f"{type(e).__name__}: {e}",time.monotonic()-start,None


def judge(code, cases, time_limit, memory_mb, output_mb, strict=False):
    if not code.strip():
        return "CE","풀이 코드가 비어 있음",0.0,[]
    if not cases:
        return "NO_TEST_DATA","등록된 테스트 케이스가 없음",0.0,[]
    details, total = [], 0.0
    for i, case in enumerate(cases,1):
        v, actual, elapsed, _ = execute(code,case["input"],time_limit,memory_mb,output_mb)
        total += elapsed
        if v == "OK":
            passed = actual == case["expected"] if strict else actual.split() == case["expected"].split()
            cv = "AC" if passed else "WA"
            details.append((case["name"],cv,elapsed,actual,case["expected"]))
            if not passed:
                return "WA",f"{i}번째 테스트 케이스 불일치",total,details
        else:
            details.append((case["name"],v,elapsed,actual,""))
            return v,f"{i}번째 테스트 케이스: {actual}",total,details
    return "AC",f"{len(cases)}개 테스트 통과",total,details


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
