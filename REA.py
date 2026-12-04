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
from html.parser import HTMLParser
from urllib.request import Request, urlopen
from urllib.parse import quote

APP = "REA"
FULL_NAME = "Reverse Engineering Anything"
VERSION = "0.8.0"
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
              verdict TEXT DEFAULT '미채점',last_run TEXT DEFAULT '',cell_index INTEGER,
              step_id INTEGER,step_title TEXT);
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
            if "step_id" not in columns:
                self.db.execute("ALTER TABLE problems ADD COLUMN step_id INTEGER")
            if "step_title" not in columns:
                self.db.execute("ALTER TABLE problems ADD COLUMN step_title TEXT")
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
                (id,title,url,path,code,hash,cell_index,step_id,step_title)
                VALUES(?,?,?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET
                  title=excluded.title,url=excluded.url,path=excluded.path,
                  code=excluded.code,hash=excluded.hash,
                  cell_index=excluded.cell_index,step_id=excluded.step_id,
                  step_title=excluded.step_title""",
                (p["id"],p["title"],p["url"],p["path"],p["code"],p["hash"],
                 p.get("cell_index"),p.get("step_id"),p.get("step_title")))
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
    if not problem_id and url:
        match = re.search(r"/problem/(\d+)",url)
        if match:
            problem_id = match.group(1)
    if not problem_id and re.fullmatch(r"\d{1,7}",Path(path).stem):
        problem_id = Path(path).stem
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


def _read_catalog(root: Path):
    """Read the generated REA catalog schema and index problem metadata by BOJ ID."""
    path = root / "catalog.json"
    if not path.is_file():
        return {}, []
    try:
        catalog = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(catalog,dict) or not isinstance(catalog.get("steps"),list):
            raise ValueError("catalog.json 형식이 올바르지 않음: steps 배열이 필요함")
        index = {}
        for step in catalog["steps"]:
            if not isinstance(step,dict):
                continue
            for problem in step.get("problems",[]):
                if not isinstance(problem,dict):
                    continue
                pid = str(problem.get("problem_id","")).strip()
                if not re.fullmatch(r"\d{1,7}",pid):
                    continue
                index[pid] = {
                    "title":str(problem.get("title") or "").strip(),
                    "url":str(problem.get("url") or "").strip(),
                    "step_id":step.get("step_id"),
                    "step_title":str(step.get("title") or step.get("step_title") or "").strip(),
                }
        warnings = []
        declared = catalog.get("problem_count")
        if isinstance(declared,int) and declared != len(index):
            warnings.append((str(path),
                f"catalog problem_count({declared})와 실제 항목 수({len(index)})가 다름"))
        return index,warnings
    except Exception as exc:
        return {},[(str(path),f"catalog.json 읽기 실패: {exc}")]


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
    catalog,catalog_warnings = _read_catalog(root)
    errors.extend(catalog_warnings)
    for item in found:
        metadata = catalog.get(item["id"])
        if metadata:
            item["step_id"] = metadata.get("step_id")
            item["step_title"] = metadata.get("step_title") or ""
            if metadata.get("title"):
                item["title"] = metadata["title"]
            if metadata.get("url") and re.fullmatch(
                r"https?://(?:www\.)?acmicpc\.net/problem/\d+",
                metadata["url"]
            ):
                item["url"] = metadata["url"]
        item.pop("_score",None)
    missing = sorted(set(catalog)-{item["id"] for item in found},key=lambda x:(int(x),x))
    if missing:
        errors.append((str(root/"catalog.json"),
            f"카탈로그에는 있지만 노트북이 없는 문제 {len(missing)}개"))
    for item in found:
        if item.get("step_id") is None:
            match = re.search(r"(?:step[-_ ]?0*(\d+)|0*(\d+)[_ .-])",str(item.get("path","")),re.I)
            if match:
                item["step_id"] = int(match.group(1) or match.group(2))
                item["step_title"] = item.get("step_title") or f"{item['step_id']}단계"
    found.sort(key=lambda p:(int(p["step_id"] or 9999),int(p["id"]),p["id"]))
    return found,errors


MAX_ZIP_TOTAL = 512 * 1024 * 1024
MAX_ZIP_FILES = 10000


def import_zip(path: Path):
    imports_dir=data_dir()/"imports"; imports_dir.mkdir(parents=True,exist_ok=True)
    dest=Path(tempfile.mkdtemp(prefix="rea-import-",dir=str(imports_dir)))
    errors,count,total=[],0,0
    with zipfile.ZipFile(path) as archive:
        members=[
            x for x in archive.infolist()
            if x.filename.lower().endswith(".ipynb")
            or PurePosixPath(x.filename.replace("\\","/")).name.lower()=="catalog.json"
        ]
        notebook_members=[x for x in members if x.filename.lower().endswith(".ipynb")]
        if len(notebook_members)>MAX_ZIP_FILES:
            raise ValueError(f"ZIP contains more than {MAX_ZIP_FILES:,} notebooks")
        for item in members:
            try:
                name=item.filename.replace("\\","/"); pure=PurePosixPath(name)
                if pure.is_absolute() or any(p in ("..","") for p in pure.parts) or re.match(r"^[A-Za-z]:",name):
                    raise ValueError("경로 이탈이 가능한 ZIP 항목")
                mode=(item.external_attr>>16)&0xFFFF
                if (mode&0o170000)==0o120000: raise ValueError("심볼릭 링크 항목")
                if item.file_size>MAX_NOTEBOOK:
                    raise ValueError("Notebook/catalog item exceeds 32 MiB")
                total+=item.file_size
                if total>MAX_ZIP_TOTAL: raise ValueError("ZIP 압축 해제 총량이 512 MiB를 초과함")
                target=dest.joinpath(*pure.parts); target.parent.mkdir(parents=True,exist_ok=True)
                payload=archive.read(item)
                if len(payload)!=item.file_size: raise ValueError("ZIP 항목 크기 검증 실패")
                if target.exists(): target=target.with_name(target.stem+"_"+str(count)+target.suffix)
                target.write_bytes(payload); count+=1
            except Exception as exc: errors.append((item.filename,str(exc)))
    if count==0 and not errors: errors.append((str(path),"ZIP 안에 ipynb 파일이 없음"))
    return dest,errors


class BOJSampleParser(HTMLParser):
    """Extract public sample input/output blocks from a BOJ problem page."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.samples = {}
        self.current = None
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "pre":
            attrs = dict(attrs)
            match = re.fullmatch(r"sample-(input|output)-(\d+)",attrs.get("id",""))
            if match:
                self.current = (match.group(1),int(match.group(2)))
                self.parts = []

    def handle_data(self, data):
        if self.current is not None:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "pre" and self.current is not None:
            self.samples[self.current] = "".join(self.parts)
            self.current = None
            self.parts = []


def fetch_boj_samples(problem_url, timeout=15):
    """Fetch paired public examples only; never submits code or accesses hidden tests."""
    match = re.search(r"https?://(?:www\.)?acmicpc\.net/problem/(\d+)",problem_url)
    if not match:
        raise ValueError("올바른 BOJ 문제 URL이 아니야.")
    url = f"https://www.acmicpc.net/problem/{match.group(1)}"
    request = Request(url,headers={"User-Agent":"Mozilla/5.0 REA-local-study/0.3"})
    with urlopen(request,timeout=timeout) as response:
        raw = response.read(8*1024*1024+1)
        if len(raw)>8*1024*1024:
            raise ValueError("BOJ 페이지가 너무 커서 중단했어.")
        charset = response.headers.get_content_charset() or "utf-8"
    parser = BOJSampleParser()
    parser.feed(raw.decode(charset,errors="replace"))
    pairs=[]
    indexes=sorted({i for kind,i in parser.samples})
    for index in indexes:
        inp=parser.samples.get(("input",index))
        out=parser.samples.get(("output",index))
        if inp is not None and out is not None:
            pairs.append((f"예제 {index}",inp,out))
    if not pairs:
        raise ValueError("페이지에서 공개 예제 입출력을 찾지 못했어.")
    return pairs



def search_boj_problems(query, limit=30, timeout=15):
    """Search public BOJ problem metadata through solved.ac; no login required."""
    query = str(query or "").strip()
    if not query:
        raise ValueError("검색어를 입력해줘.")
    url = "https://solved.ac/api/v3/search/problem?query=" + quote(query) + "&page=1"
    request = Request(url, headers={
        "User-Agent": "REA-local-study/0.8.0",
        "Accept": "application/json",
    })
    with urlopen(request, timeout=timeout) as response:
        raw = response.read(4 * 1024 * 1024 + 1)
        if len(raw) > 4 * 1024 * 1024:
            raise ValueError("검색 결과가 너무 커서 중단했어.")
    payload = json.loads(raw.decode("utf-8"))
    items = payload.get("items", []) if isinstance(payload, dict) else []
    results = []
    for item in items[:max(1, min(int(limit), 50))]:
        if not isinstance(item, dict) or not item.get("problemId"):
            continue
        pid = str(item["problemId"])
        if not re.fullmatch(r"\d{1,7}", pid):
            continue
        results.append({
            "id": pid,
            "title": str(item.get("titleKo") or item.get("title") or f"문제 {pid}"),
            "level": int(item.get("level") or 0),
            "url": f"https://www.acmicpc.net/problem/{pid}",
        })
    return results


def create_problem_notebook(problem, root: Path):
    """Create a minimal editable ipynb for a searched BOJ problem."""
    root.mkdir(parents=True, exist_ok=True)
    pid = str(problem["id"])
    safe_title = re.sub(r"[^0-9A-Za-z가-힣._-]+", "_", problem["title"]).strip("._")[:80]
    path = root / f"{pid}_{safe_title or 'problem'}.ipynb"
    if path.exists():
        path = root / f"{pid}.ipynb"
    if path.exists():
        raise FileExistsError(f"이미 노트북 파일이 있어: {path}")
    doc = {
        "cells": [
            {
                "cell_type": "markdown", "metadata": {},
                "source": [f"# {pid}. {problem['title']}\n", "\n",
                           f"문제 링크: {problem['url']}\n"],
            },
            {
                "cell_type": "code", "execution_count": None,
                "metadata": {"tags": ["solution"]}, "outputs": [],
                "source": ["# 여기에 풀이 코드를 작성하세요\n"],
            },
        ],
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3"},
            "problem_id": pid,
        },
        "nbformat": 4, "nbformat_minor": 5,
    }
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "id": pid, "title": problem["title"], "url": problem["url"],
        "path": str(path), "code": "# 여기에 풀이 코드를 작성하세요\n",
        "hash": digest("# 여기에 풀이 코드를 작성하세요\n"), "cell_index": 1,
    }

def prepare_boj_form(problem_id, code, notify=None, timeout=180):
    """Open a persistent local browser profile and prefill BOJ's submission form.

    The user logs in through BOJ's own page and manually presses Submit.
    This deliberately does not automate CAPTCHA or the final submission click.
    Requires optional Playwright: pip install playwright; playwright install chromium.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "브라우저 자동 입력 기능에는 Playwright가 필요해. "
            "설치 후 'playwright install chromium'을 실행하거나 기본 제출 준비를 사용해."
        ) from exc

    profile = data_dir() / "boj-browser-profile"
    profile.mkdir(parents=True,exist_ok=True)
    url = f"https://www.acmicpc.net/submit/{int(problem_id)}"
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile),headless=False
        )
        try:
            page = context.new_page()
            page.goto(url,wait_until="domcontentloaded",timeout=45000)
            source = page.locator("#source, textarea[name='source'], textarea").first
            source.wait_for(state="visible",timeout=int(timeout)*1000)

            language_selected = False
            for select in page.locator("select").all():
                try:
                    options = select.locator("option").all()
                    for option in options:
                        label = (option.inner_text() or "").strip().lower()
                        value = option.get_attribute("value")
                        if value and "python 3" in label and "pypy" not in label:
                            select.select_option(value=value)
                            language_selected = True
                            break
                    if language_selected:
                        break
                except Exception:
                    continue

            source.fill(code)
            return_message = (
                "BOJ 제출 양식을 열고 코드를 입력했어. "
                + ("Python 3 언어도 선택했어. " if language_selected else
                   "언어 선택은 직접 확인해 줘. ")
                + "코드와 문제 번호를 확인한 뒤 BOJ 페이지에서 직접 제출 버튼을 눌러."
            )
            if notify:
                notify(return_message)
            # Keep the browser open for the user's final review and manual submit.
            page.wait_for_event("close",timeout=0)
            return return_message
        finally:
            context.close()


def write_notebook_solution(problem, code):
    """Atomically save edited code into the selected notebook's solution cell."""
    path = Path(problem["path"])
    if not path.is_file():
        raise FileNotFoundError(f"Notebook not found: {path}")
    raw = path.read_bytes()
    if len(raw) > MAX_NOTEBOOK:
        raise ValueError("Notebook exceeds configured size limit")
    current = notebook_info(raw,str(path))
    if current and str(current["id"]) != str(problem["id"]):
        raise ValueError(
            f"선택한 문제 ID({problem['id']})와 실제 노트북 ID({current['id']})가 달라 저장을 중단했어."
        )
    doc = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(doc,dict) or not isinstance(doc.get("cells"),list):
        raise ValueError("Invalid notebook structure")
    cells = doc["cells"]
    # Re-detect the target so moved cells cannot cause accidental overwrites.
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
        with temp.open("w",encoding="utf-8",newline="\n") as handle:
            handle.write(payload)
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

    def call(args,timeout=30,cwd=None):
        result = subprocess.run([git,"-C",str(cwd or path.parent),*args],capture_output=True,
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
    if branch != "rea/boj-local-judge":
        raise RuntimeError(
            f"보호 정책: rea/boj-local-judge 브랜치에서만 자동 반영 가능 (현재: {branch})"
        )
    call(["remote","get-url","origin"])
    call(["add","--",relative],cwd=root)
    staged = subprocess.run([git,"-C",str(root),"diff","--cached","--quiet","--",relative])
    if staged.returncode == 0:
        return "원격 반영할 변경 사항이 없음"
    if staged.returncode not in (0,1):
        raise RuntimeError("Git stage 상태 확인 실패")
    message = f"REA: save BOJ {problem_id} notebook"
    call(["-c","core.quotepath=false","commit","-m",message,"--",relative],timeout=60,cwd=root)
    try:
        call(["push","-u","origin",branch],timeout=90)
    except Exception as exc:
        raise RuntimeError(f"로컬 커밋은 완료됐지만 push 실패. 강제 덮어쓰기는 하지 않았어. {exc}") from exc
    return f"GitHub 반영 완료: {branch}"


def _current_vms_bytes():
    """Read current virtual address-space size where procfs is available."""
    try:
        pages = int(Path("/proc/self/statm").read_text().split()[0])
        return pages * int(os.sysconf("SC_PAGE_SIZE"))
    except (OSError,ValueError,IndexError,AttributeError):
        return 0


def _limits(memory_mb, time_limit, output_mb, baseline_vms=0):
    import resource
    # RLIMIT_AS applies to the whole Python interpreter, not just user objects.
    # Add the parent interpreter's inherited VMS so the configured limit measures
    # the contestant process's additional address-space budget.
    memory = int(memory_mb)*1024*1024 + max(0,int(baseline_vms))
    if not baseline_vms:
        memory += 64*1024*1024
    output = int(output_mb)*1024*1024
    cpu = max(1,math.ceil(float(time_limit)))
    resource.setrlimit(resource.RLIMIT_AS,(memory,memory))
    resource.setrlimit(resource.RLIMIT_CPU,(cpu,cpu+1))
    resource.setrlimit(resource.RLIMIT_FSIZE,(output,output))


def _windows_job_limit(process, memory_mb):
    """Try a Job Object; return None when the host disallows nested job assignment."""
    import ctypes
    from ctypes import wintypes

    size_t = ctypes.c_size_t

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
            ("Affinity",size_t),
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
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p,wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD
    ]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE,wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE,wintypes.UINT]
    kernel32.TerminateJobObject.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    job = kernel32.CreateJobObjectW(None,None)
    if not job:
        return None,kernel32
    info = EXTENDED_LIMIT()
    info.BasicLimitInformation.LimitFlags = 0x00000100 | 0x00002000
    info.ProcessMemoryLimit = int(memory_mb)*1024*1024
    if not kernel32.SetInformationJobObject(job,9,ctypes.byref(info),ctypes.sizeof(info)):
        kernel32.CloseHandle(job)
        return None,kernel32
    if not kernel32.AssignProcessToJobObject(job,wintypes.HANDLE(int(process._handle))):
        # Nested Job Objects may be prohibited by CI runners or managed PCs.
        # The caller falls back to GetProcessMemoryInfo polling for this process.
        kernel32.CloseHandle(job)
        return None,kernel32
    return job,kernel32


def _windows_process_memory_bytes(process):
    """Return this process's private commit usage (bytes) on Windows."""
    import ctypes
    from ctypes import wintypes

    size_t = ctypes.c_size_t

    class PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
        _fields_ = [
            ("cb",wintypes.DWORD),
            ("PageFaultCount",wintypes.DWORD),
            ("PeakWorkingSetSize",size_t),
            ("WorkingSetSize",size_t),
            ("QuotaPeakPagedPoolUsage",size_t),
            ("QuotaPagedPoolUsage",size_t),
            ("QuotaPeakNonPagedPoolUsage",size_t),
            ("QuotaNonPagedPoolUsage",size_t),
            ("PagefileUsage",size_t),
            ("PeakPagefileUsage",size_t),
            ("PrivateUsage",size_t),
        ]

    psapi = ctypes.WinDLL("psapi",use_last_error=True)
    psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,ctypes.POINTER(PROCESS_MEMORY_COUNTERS_EX),wintypes.DWORD
    ]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    counters = PROCESS_MEMORY_COUNTERS_EX()
    counters.cb = ctypes.sizeof(counters)
    handle = wintypes.HANDLE(int(process._handle))
    if not psapi.GetProcessMemoryInfo(handle,ctypes.byref(counters),counters.cb):
        raise OSError(ctypes.get_last_error(),"GetProcessMemoryInfo failed")
    return int(counters.PrivateUsage)



def _kill_process(process, job=None, kernel32=None):
    if os.name == "nt":
        if job and kernel32:
            import ctypes
            if not kernel32.TerminateJobObject(job,1):
                raise OSError(ctypes.get_last_error(),"TerminateJobObject failed")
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
            with inp.open("rb") as stdin_file, (root/"stdout.bin").open("w+b") as stdout_file, (root/"stderr.bin").open("w+b") as stderr_file:
                kwargs = {}
                if os.name == "nt":
                    kwargs["creationflags"] = getattr(subprocess,"CREATE_NEW_PROCESS_GROUP",0)
                else:
                    baseline_vms = _current_vms_bytes()
                    kwargs["preexec_fn"] = lambda:_limits(
                        memory_mb,time_limit,output_mb,baseline_vms
                    )
                    kwargs["start_new_session"] = True
                process = subprocess.Popen(
                    [sys.executable,"-X","utf8","-I",str(script)],stdin=stdin_file,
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
                    if os.name == "nt":
                        try:
                            if _windows_process_memory_bytes(process) > int(memory_mb)*1024*1024:
                                verdict = "MLE"
                                break
                        except OSError as exc:
                            verdict = "JE"
                            windows_memory_error = f"{type(exc).__name__}: {exc}"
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
                    if verdict == "OLE":
                        detail = "출력 제한 초과"
                    elif verdict == "MLE":
                        detail = "메모리 제한 초과"
                    elif verdict == "JE":
                        detail = windows_memory_error
                    else:
                        detail = "시간 제한 초과"
                    return verdict,detail,elapsed,None
                if out_size > max_output or err_size > 2*1024*1024:
                    return "OLE","출력 제한 초과",elapsed,None
                stdout_file.seek(0)
                actual = stdout_file.read(max_output+1).decode("utf-8",errors="replace")
                stderr_file.seek(0)
                stderr = stderr_file.read(4000).decode("utf-8",errors="replace")
                code_rc = process.returncode
                if code_rc:
                    lower_error = stderr.lower()
                    if "memoryerror" in lower_error:
                        return "MLE",stderr,elapsed,None
                    if "file too large" in lower_error or "errno 27" in lower_error:
                        return "OLE",stderr or "output file size limit exceeded",elapsed,None
                    if os.name != "nt" and code_rc == -getattr(signal,"SIGXFSZ",25):
                        return "OLE","출력 파일 크기 제한 초과",elapsed,None
                    if os.name != "nt" and code_rc == -getattr(signal,"SIGXCPU",24):
                        return "TLE","CPU 시간 제한 초과",elapsed,None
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


def should_publish(verdict, sync_enabled, saved_hash, code):
    """Only the exact saved source that passed every local test may be published."""
    return bool(
        sync_enabled and verdict == "AC" and saved_hash
        and saved_hash == digest(code)
    )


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
    """Polling watcher with its own stop event; safe to switch folders."""
    def __init__(self,root,events):
        super().__init__(daemon=True); self.root=Path(root); self.events=events
        self.stop_event=threading.Event(); self.seen={}
    def stop(self): self.stop_event.set()
    def run(self):
        pending={}
        while not self.stop_event.is_set():
            current={}
            for base,dirs,files in os.walk(self.root,followlinks=False):
                dirs[:]=[d for d in dirs if d not in {
                    ".git","__pycache__",".ipynb_checkpoints",".venv","venv","node_modules"}]
                for name in files:
                    if name.lower().endswith(".ipynb"):
                        path=Path(base)/name
                        if path.is_symlink(): continue
                        try:
                            st=path.stat(); current[str(path)]=(st.st_size,st.st_mtime_ns)
                        except OSError: pass
            now=time.monotonic()
            for path,sig in current.items():
                if self.seen.get(path)!=sig: pending[path]=(now,sig)
            for path,(when,sig) in list(pending.items()):
                if now-when>=STABLE and current.get(path)==sig:
                    try:
                        item=notebook_info(Path(path).read_bytes(),path)
                        if item: self.events.put(("changed",item))
                    except Exception as exc: self.events.put(("watch_error",f"{path}: {exc}"))
                    self.seen[path]=sig; pending.pop(path,None)
            self.stop_event.wait(POLL)


def self_test():
    global data_dir
    tests=[
        ("A+B AC","a,b=map(int,input().split());print(a+b)","2 3\n","5\n","AC",1.5),
        ("A+B WA","a,b=map(int,input().split());print(a-b)","2 3\n","5\n","WA",1.5),
        ("syntax CE","def x(:\n pass","","","CE",1.5),
        ("runtime RE","raise ValueError('x')","","","RE",1.5),
        ("loop TLE","while True: pass","","","TLE",0.9),
        ("output OLE","print('x' * 2_000_000)","","","OLE",2.0)]
    ok=True
    for name,code,stdin,expected,want,tl in tests:
        result=judge(code,[{"name":"test","input":stdin,"expected":expected}],tl,256,1)
        got=result[0]
        passed=got==want; ok &= passed
        diagnostic = result[1]
        if not passed and result[3]:
            diagnostic += " | actual=" + repr(result[3][0].get("actual",""))[:500]
        print(("PASS" if passed else "FAIL"),name,"expected",want,"got",got,"detail",diagnostic)
    got=judge("print(1)",[],1.5,256,1)[0]; passed=got=="NO_TEST_DATA"; ok &= passed
    print(("PASS" if passed else "FAIL"),"no test data",got)
    sample=[{"name":"spaces","input":"","expected":"1  2\n"}]
    token=judge("print('1 2')",sample,1.5,256,1,False)[0]
    exact=judge("print('1 2')",sample,1.5,256,1,True)[0]
    passed=token=="AC" and exact=="WA"; ok &= passed
    print(("PASS" if passed else "FAIL"),"strict/token comparison",token,exact)
    parser = BOJSampleParser()
    parser.feed(
        '<pre id="sample-input-1">1 2\n</pre>'
        '<pre id="sample-output-1">3\n</pre>'
        '<pre id="sample-input-2">&lt;tag&gt;</pre>'
        '<pre id="sample-output-2">&amp;</pre>'
    )
    sample_ok = parser.samples.get(("input",1))=="1 2\n"
    sample_ok &= parser.samples.get(("output",1))=="3\n"
    sample_ok &= parser.samples.get(("input",2))=="<tag>"
    sample_ok &= parser.samples.get(("output",2))=="&"
    ok &= sample_ok
    print(("PASS" if sample_ok else "FAIL"),"BOJ public sample HTML parser")
    publish_tests = [
        ("AC saved",should_publish("AC",True,digest("print(1)"),"print(1)"),True),
        ("WA blocked",should_publish("WA",True,digest("print(1)"),"print(1)"),False),
        ("unsaved blocked",should_publish("AC",True,"","print(1)"),False),
        ("stale source blocked",should_publish("AC",True,digest("print(1)"),"print(2)"),False),
        ("sync disabled",should_publish("AC",False,digest("print(1)"),"print(1)"),False),
    ]
    for name,got,want in publish_tests:
        passed = got == want
        ok &= passed
        print(("PASS" if passed else "FAIL"),"GitHub publish gate:",name)
    # Notebook regression tests: import/scan 572 files, safe save, corrupt input,
    # ZIP ingestion, and SQLite persistence across Database instances.
    original_data_dir = data_dir
    try:
        with tempfile.TemporaryDirectory(prefix="rea-selftest-") as temp:
            temp_path = Path(temp)
            data_root = temp_path / "appdata"
            data_root.mkdir()
            data_dir = lambda: data_root

            notebook_root = temp_path / "notebooks"
            notebook_root.mkdir()
            template = {
                "cells": [
                    {"cell_type":"markdown","metadata":{},"source":["# 1000. Test Problem\n"]},
                    {"cell_type":"code","execution_count":None,
                     "metadata":{"tags":["solution"]},"outputs":[],"source":["print('old')\n"]}
                ],
                "metadata":{"problem_id":"1000"},"nbformat":4,"nbformat_minor":5
            }
            catalog = {
                "source":"boj","problem_count":572,
                "steps":[{"step_id":1,"title":"입출력","url":"https://www.acmicpc.net/step/1",
                    "problems":[{"problem_id":str(number),
                        "title":f"Catalog Problem {number}",
                        "url":f"https://www.acmicpc.net/problem/{number}",
                        "step_id":1,"step_title":"입출력"}
                        for number in range(1000,1572)]}]
            }
            (notebook_root/"catalog.json").write_text(
                json.dumps(catalog,ensure_ascii=False),encoding="utf-8"
            )
            for number in range(1000,1572):
                item = dict(template)
                item["metadata"] = {"problem_id":str(number)}
                (notebook_root/f"{number}.ipynb").write_text(
                    json.dumps(item),encoding="utf-8"
                )
            (notebook_root/"broken.ipynb").write_text("{not valid json",encoding="utf-8")
            found,errors = scan(notebook_root)
            catalog_applied = next(x for x in found if x["id"]=="1000")
            passed = (len(found)==572
                      and any("Invalid notebook JSON" in msg for _,msg in errors)
                      and catalog_applied["title"]=="Catalog Problem 1000")
            ok &= passed
            print(("PASS" if passed else "FAIL"),"572 notebook scan + corrupt notebook",
                  f"found={len(found)} errors={len(errors)}")

            p = next(x for x in found if x["id"]=="1000")
            write_notebook_solution(p,"a,b=map(int,input().split()); print(a+b)")
            reread = notebook_info(Path(p["path"]).read_bytes(),p["path"])
            passed = reread["code"]=="a,b=map(int,input().split()); print(a+b)"
            ok &= passed
            print(("PASS" if passed else "FAIL"),"save solution into notebook cell")

            archive_path = temp_path/"notebooks.zip"
            with zipfile.ZipFile(archive_path,"w",zipfile.ZIP_DEFLATED) as archive:
                archive.write(Path(p["path"]),arcname="1000.ipynb")
                archive.writestr("catalog.json",json.dumps({
                    "source":"boj","problem_count":1,
                    "steps":[{"step_id":1,"title":"입출력","url":"https://www.acmicpc.net/step/1",
                        "problems":[{"problem_id":"1000","title":"Catalog A+B",
                            "url":"https://www.acmicpc.net/problem/1000"}]}]
                },ensure_ascii=False))
            extracted,zip_errors = import_zip(archive_path)
            zip_found,scan_errors = scan(extracted)
            passed = (len(zip_found)==1 and zip_found[0]["id"]=="1000"
                      and zip_found[0]["title"]=="Catalog A+B"
                      and not scan_errors)
            ok &= passed
            print(("PASS" if passed else "FAIL"),"ZIP import + notebook scan",
                  f"found={len(zip_found)} errors={len(zip_errors)+len(scan_errors)}")

            db = Database()
            db.put_problem(reread)
            db.add_case("1000","A+B","2 3\n","5\n")
            db.record("1000","AC","1개 테스트 케이스 통과",0.01,
                      [{"case_id":1,"name":"A+B","verdict":"AC","elapsed":0.01,
                        "actual":"5\n","expected":"5\n"}])
            db.close()
            db = Database()
            persisted = (db.problem("1000") or {}).get("verdict")=="AC"
            persisted &= len(db.cases("1000"))==1 and len(db.history("1000"))==1
            persisted &= len(db.case_results("1000"))==1
            db.close()
            ok &= persisted
            print(("PASS" if persisted else "FAIL"),"SQLite restart persistence")
    except Exception as exc:
        ok = False
        print("FAIL","notebook integration regression",f"{type(exc).__name__}: {exc}")
    finally:
        data_dir = original_data_dir

    return ok


def merge_official_step5(source: Path, destination: Path):
    """Add missing notebooks from the official BOJ step 5 supplement."""
    source = Path(source)
    destination = Path(destination)
    if not source.is_dir():
        return 0
    destination.mkdir(parents=True, exist_ok=True)
    existing_ids = set()
    for path in destination.rglob("*.ipynb"):
        try:
            item = notebook_info(path.read_bytes(), str(path))
            if item:
                existing_ids.add(item["id"])
        except OSError:
            continue
    target_dir = destination / "05_문자열"
    target_dir.mkdir(parents=True, exist_ok=True)
    added = 0
    for path in sorted(source.rglob("*.ipynb")):
        try:
            item = notebook_info(path.read_bytes(), str(path))
        except OSError:
            continue
        if not item or item["id"] in existing_ids:
            continue
        target = target_dir / path.name
        if target.exists():
            target = target_dir / f'{item["id"]}.ipynb'
        if target.exists():
            continue
        shutil.copy2(path, target)
        existing_ids.add(item["id"])
        added += 1

    # Merge the supplement manifest into the main catalog so the UI can
    # identify the stage title as well as the stage number.
    manifest_path = source / "step.json"
    catalog_path = destination / "catalog.json"
    if manifest_path.is_file() and catalog_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            catalog = json.loads(catalog_path.read_text(encoding="utf-8-sig"))
            steps = catalog.setdefault("steps", [])
            steps[:] = [step for step in steps
                        if int(step.get("step_id", -1)) != int(manifest["step"])]
            steps.append({
                "step_id": int(manifest["step"]),
                "title": manifest["title"],
                "url": manifest.get("source", ""),
                "problems": manifest["problems"],
            })
            steps.sort(key=lambda step: int(step.get("step_id", 9999)))
            catalog["problem_count"] = len({
                str(problem.get("problem_id"))
                for step in steps for problem in step.get("problems", [])
            })
            catalog_path.write_text(
                json.dumps(catalog, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8"
            )
        except Exception:
            # Notebook discovery still works if an older catalog schema is present.
            pass
    return added


class REAWindow:
    def __init__(self):
        self.db=Database(); self.root=tk.Tk()
        self.root.title(f"{APP} — {FULL_NAME} v{VERSION}")
        self.root.geometry("1280x800"); self.root.minsize(980,620)
        self.events=queue.Queue(); self.watcher=None; self.root_path=None
        self.selected=None; self.batch_running=False
        self.publishable_hashes={}
        self.publishing=set()
        self.auto=tk.BooleanVar(value=self.db.setting("auto",True))
        self.strict=tk.BooleanVar(value=self.db.setting("strict",False))
        # Saving should attempt the requested remote sync by default; users can opt out.
        self.git_sync=tk.BooleanVar(value=self.db.setting("git_sync",True))
        self._build(); self.refresh()
        self.root.after(150,self.process_events)
        self.root.protocol("WM_DELETE_WINDOW",self.close)
        # Load the repository's bundled BOJ archive automatically on first launch.
        self.root.after(250,self.load_bundled_data)

    def _build(self):
        top=ttk.Frame(self.root,padding=10); top.pack(fill="x")
        ttk.Label(top,text="REA",font=("Segoe UI",22,"bold")).pack(side="left")
        ttk.Label(top,text=f"{FULL_NAME} · BOJ Notebook Local Judge").pack(side="left",padx=12)
        ttk.Button(top,text="전체 채점",command=self.grade_all).pack(side="right",padx=3)
        ttk.Button(top,text="BOJ 문제 검색·추가",command=self.search_boj_dialog).pack(side="right",padx=3)
        ttk.Button(top,text="자가 진단",command=self.run_self_test_gui).pack(side="right",padx=3)
        ttk.Button(top,text="폴더 불러오기",command=self.load_folder).pack(side="right",padx=3)
        ttk.Button(top,text="ZIP 불러오기",command=self.load_zip).pack(side="right",padx=3)
        pan=ttk.Panedwindow(self.root,orient="horizontal")
        pan.pack(fill="both",expand=True,padx=10,pady=5)
        left,right=ttk.Frame(pan,padding=5),ttk.Frame(pan,padding=8)
        pan.add(left,weight=1); pan.add(right,weight=3)
        self.query=tk.StringVar(); ttk.Label(left,text="문제 검색").pack(anchor="w")
        ent=ttk.Entry(left,textvariable=self.query); ent.pack(fill="x",pady=4)
        ttk.Label(left,text="문제집 단계").pack(anchor="w",pady=(5,0))
        self.step_filter=tk.StringVar(value="전체 단계")
        self.step_combo=ttk.Combobox(left,textvariable=self.step_filter,state="readonly")
        self.step_combo.pack(fill="x",pady=3)
        self.step_combo.bind("<<ComboboxSelected>>",lambda _e:self.refresh())
        self.query.trace_add("write",lambda *_:self.refresh())
        self.tree=ttk.Treeview(left,columns=("id","title","verdict"),show="headings")
        for col,label,width in (("id","ID",65),("title","제목",220),("verdict","판정",85)):
            self.tree.heading(col,text=label); self.tree.column(col,width=width)
        self.tree.pack(fill="both",expand=True); self.tree.bind("<<TreeviewSelect>>",self.select)
        ttk.Label(right,text="문제 상세",font=("Segoe UI",15,"bold")).pack(anchor="w")
        self.meta=tk.StringVar(value="Notebook 폴더 또는 ZIP을 불러와.")
        ttk.Label(right,textvariable=self.meta,wraplength=900).pack(anchor="w",pady=5)
        bar=ttk.Frame(right); bar.pack(fill="x",pady=5)
        self.result=tk.StringVar(value="대기 중")
        ttk.Label(bar,textvariable=self.result,font=("Segoe UI",11,"bold")).pack(side="left")
        self.actions=ttk.Frame(right); self.actions.pack(fill="x")
        self.tabs=ttk.Notebook(right); self.tabs.pack(fill="both",expand=True,pady=5)
        code_tab,case_tab,history_tab=ttk.Frame(self.tabs),ttk.Frame(self.tabs),ttk.Frame(self.tabs)
        self.tabs.add(code_tab,text="풀이 코드"); self.tabs.add(case_tab,text="테스트 케이스")
        self.tabs.add(history_tab,text="채점 기록")
        self.code=tk.Text(code_tab,wrap="none",font=("Consolas",10),undo=True)
        self.code.pack(fill="both",expand=True)
        scroll=ttk.Scrollbar(code_tab,orient="vertical",command=self.code.yview)
        scroll.pack(side="right",fill="y"); self.code.configure(yscrollcommand=scroll.set)
        self.testtree=ttk.Treeview(case_tab,columns=("name","verdict","elapsed"),show="headings",height=14)
        for col,label,width in (("name","테스트 케이스",260),("verdict","최근 결과",110),("elapsed","시간(초)",100)):
            self.testtree.heading(col,text=label); self.testtree.column(col,width=width,anchor="w")
        self.testtree.pack(fill="both",expand=True,pady=4); self.testtree.bind("<Double-1>",self.show_case_detail)
        bar=ttk.Frame(case_tab); bar.pack(fill="x")
        ttk.Button(bar,text="직접 추가",command=self.add_case).pack(side="left")
        ttk.Button(bar,text=".in/.out 1쌍",command=self.import_case).pack(side="left",padx=5)
        ttk.Button(bar,text="폴더 일괄 가져오기",command=self.import_case_folder).pack(side="left")
        ttk.Button(bar,text="BOJ 공개 예제",command=self.import_boj_samples).pack(side="left",padx=5)
        ttk.Button(bar,text="선택 삭제",command=self.delete_case).pack(side="left",padx=5)
        self.history=tk.Text(history_tab,state="disabled",wrap="word"); self.history.pack(fill="both",expand=True)
        bottom=ttk.Frame(self.root,padding=8); bottom.pack(fill="x")
        self.status=tk.StringVar(value="준비"); ttk.Label(bottom,textvariable=self.status).pack(side="left")
        ttk.Checkbutton(bottom,text="저장 시 GitHub 원격 반영",variable=self.git_sync,
            command=lambda:self.db.set_setting("git_sync",self.git_sync.get())).pack(side="right")
        ttk.Checkbutton(bottom,text="자동 채점",variable=self.auto,
            command=lambda:self.db.set_setting("auto",self.auto.get())).pack(side="right",padx=10)
        ttk.Checkbutton(bottom,text="엄격 비교",variable=self.strict,
            command=lambda:self.db.set_setting("strict",self.strict.get())).pack(side="right",padx=10)



    def run_self_test_gui(self):
        if getattr(self,"self_test_running",False):
            messagebox.showinfo("자가 진단","자가 진단이 이미 실행 중이야."); return
        self.self_test_running=True
        self.status.set("REA 자가 진단 실행 중...")
        def worker():
            try:
                result=subprocess.run(
                    [sys.executable,str(Path(__file__).resolve()),"--self-test"],
                    capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=180
                )
                output=(result.stdout or "")+("\\n"+result.stderr if result.stderr else "")
                self.events.put(("self_test_done",(result.returncode,output)))
            except Exception as exc:
                self.events.put(("self_test_done",(2,str(exc))))
        threading.Thread(target=worker,daemon=True).start()

    def search_boj_dialog(self):
        win=tk.Toplevel(self.root); win.title("BOJ 문제 검색 및 추가"); win.geometry("760x520")
        win.transient(self.root)
        self.problem_search_window=win; self.problem_search_results=[]
        top=ttk.Frame(win,padding=10); top.pack(fill="x")
        query=tk.StringVar()
        entry=ttk.Entry(top,textvariable=query); entry.pack(side="left",fill="x",expand=True)
        status=tk.StringVar(value="문제 제목, 번호 또는 solved.ac 검색 문법으로 검색해.")
        self.problem_search_status=status
        ttk.Label(win,textvariable=status).pack(fill="x",padx=10)
        tree=ttk.Treeview(win,columns=("id","title","level"),show="headings")
        for col,label,width in (("id","문제 번호",90),("title","문제 제목",480),("level","난이도",100)):
            tree.heading(col,text=label); tree.column(col,width=width,anchor="w")
        tree.pack(fill="both",expand=True,padx=10,pady=8)
        self.problem_search_tree=tree
        def search():
            term=query.get().strip()
            if not term:
                messagebox.showinfo("문제 검색","검색어를 입력해줘.",parent=win); return
            status.set("solved.ac에서 문제 검색 중...")
            def worker():
                try:
                    found=search_boj_problems(term)
                    self.events.put(("problem_search",(found,None)))
                except Exception as exc:
                    self.events.put(("problem_search",([],str(exc))))
            threading.Thread(target=worker,daemon=True).start()
        def add_selected():
            selection=tree.selection()
            if not selection:return
            pid=selection[0]
            problem=next((x for x in self.problem_search_results if x["id"]==pid),None)
            if not problem:return
            existing=self.db.problem(pid)
            if existing:
                messagebox.showinfo("이미 추가된 문제",f"{pid}번은 이미 목록에 있어.",parent=win)
                self.tree.selection_set(pid); self.tree.focus(pid); self.select()
                return
            root=self.root_path
            if root is None or not Path(root).is_dir() or Path(root).parent.name=="imports":
                root=data_dir()/"notebooks"
            try:
                record=create_problem_notebook(problem,Path(root))
                self.db.put_problem(record)
                self.root_path=Path(root)
                self.start_watch(self.root_path)
                self.refresh()
                self.tree.selection_set(pid); self.tree.focus(pid); self.select()
                status.set(f"{pid}번 문제를 노트북으로 추가했어.")
                messagebox.showinfo("문제 추가 완료",
                    f"{pid}. {problem['title']}\\n\\n저장 위치:\\n{record['path']}",parent=win)
            except Exception as exc:
                messagebox.showerror("문제 추가 실패",str(exc),parent=win)
        ttk.Button(top,text="검색",command=search).pack(side="left",padx=6)
        bottom=ttk.Frame(win,padding=10); bottom.pack(fill="x")
        ttk.Button(bottom,text="선택한 문제 추가",command=add_selected).pack(side="right")
        ttk.Button(bottom,text="닫기",command=win.destroy).pack(side="right",padx=6)
        entry.bind("<Return>",lambda _event:search())
        entry.focus_set()

    def refresh(self):
        q=self.query.get().lower().strip()
        problems=self.db.problems()
        steps={}
        for p in problems:
            sid=p.get("step_id")
            if sid is not None:
                steps[int(sid)]=p.get("step_title") or f"{sid}단계"
        choices=["전체 단계"]+[f"{sid}단계 · {steps[sid]}" for sid in sorted(steps)]
        if hasattr(self,"step_combo"):
            current=self.step_filter.get()
            self.step_combo["values"]=choices
            if current not in choices:
                self.step_filter.set("전체 단계")
        selected=self.step_filter.get() if hasattr(self,"step_filter") else "전체 단계"
        selected_id=None
        if selected!="전체 단계":
            try:selected_id=int(selected.split("단계",1)[0])
            except ValueError:pass
        for item in self.tree.get_children(): self.tree.delete(item)
        for p in problems:
            if selected_id is not None and p.get("step_id")!=selected_id: continue
            if q and q not in (p["id"]+" "+p["title"]).lower(): continue
            self.tree.insert("","end",iid=p["id"],values=(p["id"],p["title"],p["verdict"]))

    def select(self,event=None):
        sel=self.tree.selection()
        if not sel:return
        self.selected=sel[0]; p=self.db.problem(self.selected)
        if not p:return
        self.meta.set(f'{p["id"]} · {p["title"]}\n{p["url"]}\n{p["path"]}\n마지막 채점: {p["last_run"] or "-"}')
        self.code.delete("1.0","end"); self.code.insert("1.0",p["code"] or "")
        self.code.edit_modified(False); self.result.set("현재 판정: "+p["verdict"])
        for w in self.actions.winfo_children(): w.destroy()
        ttk.Button(self.actions,text="저장 + 채점",command=self.save_and_grade).pack(side="left",padx=2)
        ttk.Button(self.actions,text="빠른 채점",command=self.grade).pack(side="left",padx=2)
        ttk.Button(self.actions,text="BOJ 열기",command=lambda:webbrowser.open(p["url"])).pack(side="left",padx=2)
        ttk.Button(self.actions,text="BOJ 제출 준비",command=self.prepare_boj_submission).pack(side="left",padx=2)
        ttk.Button(self.actions,text="제출 현황",command=lambda:webbrowser.open(
            f"https://www.acmicpc.net/status?problem_id={p['id']}"
        )).pack(side="left",padx=2)
        ttk.Button(self.actions,text="제한값",command=self.limits).pack(side="left",padx=2)
        self.refresh_cases(); self.refresh_history()

    def refresh_cases(self):
        if not self.selected:return
        for item in self.testtree.get_children(): self.testtree.delete(item)
        results={r.get("case_id"):r for r in self.db.case_results(self.selected)}
        for c in self.db.cases(self.selected):
            r=results.get(c["case_id"],{})
            self.testtree.insert("","end",iid=str(c["case_id"]),values=(
                c["name"],r.get("verdict","미실행"),f'{r.get("elapsed",0):.3f}' if r else "-"))

    def refresh_history(self):
        if not self.selected:return
        self.history.configure(state="normal"); self.history.delete("1.0","end")
        for h in self.db.history(self.selected):
            self.history.insert("end",f'{h["created"]}  {h["verdict"]}  {h["elapsed"]:.3f}s\n{h["detail"]}\n\n')
        self.history.configure(state="disabled")

    def add_case(self):
        if not self.selected:return
        win=tk.Toplevel(self.root); win.title("테스트 케이스 추가"); win.geometry("760x520")
        frm=ttk.Frame(win,padding=10); frm.pack(fill="both",expand=True)
        name=ttk.Entry(frm); name.insert(0,f"Test {len(self.db.cases(self.selected))+1}"); name.pack(fill="x")
        panes=ttk.Panedwindow(frm,orient="horizontal"); panes.pack(fill="both",expand=True,pady=8)
        left,right=ttk.Frame(panes),ttk.Frame(panes); panes.add(left); panes.add(right)
        ttk.Label(left,text="표준 입력").pack(anchor="w"); ttk.Label(right,text="예상 출력").pack(anchor="w")
        inp,out=tk.Text(left),tk.Text(right); inp.pack(fill="both",expand=True); out.pack(fill="both",expand=True)
        def save():
            self.db.add_case(self.selected,name.get().strip() or "Test",
                inp.get("1.0","end-1c"),out.get("1.0","end-1c"))
            self.refresh_cases(); win.destroy()
        ttk.Button(frm,text="등록",command=save).pack(anchor="e")

    def import_case(self):
        if not self.selected:return
        source=filedialog.askopenfilename(filetypes=[("Input","*.in"),("All","*.*")])
        if not source:return
        source=Path(source); target=source.with_suffix(".out")
        if not target.is_file():
            answer=filedialog.askopenfilename(filetypes=[("Output","*.out"),("All","*.*")])
            if not answer:return
            target=Path(answer)
        try:
            self.db.add_case(self.selected,source.stem,source.read_text(encoding="utf-8-sig"),
                target.read_text(encoding="utf-8-sig"))
            self.refresh_cases(); self.status.set(f"테스트 케이스 가져옴: {source.stem}")
        except Exception as exc: messagebox.showerror("파일 오류",str(exc))

    def import_case_folder(self):
        if not self.selected:return
        folder=filedialog.askdirectory(title="같은 이름의 .in/.out 파일이 있는 폴더")
        if not folder:return
        imported,missing,errors=0,[],[]
        for source in sorted(Path(folder).glob("*.in")):
            target=source.with_suffix(".out")
            if not target.is_file(): missing.append(source.name); continue
            try:
                self.db.add_case(self.selected,source.stem,source.read_text(encoding="utf-8-sig"),
                    target.read_text(encoding="utf-8-sig")); imported+=1
            except Exception as exc: errors.append(f"{source.name}: {exc}")
        self.refresh_cases(); self.status.set(f"테스트 케이스 {imported}개 가져옴")
        if missing or errors:
            messagebox.showwarning("일부 파일 건너뜀",
                f"가져옴: {imported}개\n짝이 없는 .out: {len(missing)}개\n오류: {len(errors)}개\n"+
                "\n".join(missing[:8]+errors[:8]))

    def import_boj_samples(self):
        if not self.selected:return
        pid=self.selected
        p=self.db.problem(pid)
        self.status.set(f"{pid}: BOJ 공개 예제 가져오는 중...")
        def worker():
            try:
                pairs=fetch_boj_samples(p["url"])
                self.events.put(("samples_imported",(pid,pairs,None)))
            except Exception as exc:
                self.events.put(("samples_imported",(pid,[],str(exc))))
        threading.Thread(target=worker,daemon=True).start()

    def delete_case(self):
        if not self.selected:return
        sel=self.testtree.selection()
        if sel:self.db.delete_case(int(sel[0])); self.refresh_cases()

    def show_case_detail(self,event=None):
        sel=self.testtree.selection()
        if not sel or not self.selected:return
        cid=int(sel[0])
        case=next((x for x in self.db.cases(self.selected) if x["case_id"]==cid),None)
        result=next((x for x in self.db.case_results(self.selected) if x.get("case_id")==cid),None)
        if not case:return
        win=tk.Toplevel(self.root); win.title(f"테스트 상세 · {case['name']}"); win.geometry("900x650")
        if result: ttk.Label(win,text=f'{result["verdict"]} · {result["elapsed"]:.3f}s').pack(anchor="w",padx=10,pady=8)
        for label,value in (("표준 입력",case["input"]),("예상 출력",case["expected"]),
            ("실제 출력",result.get("actual","") if result else "아직 실행 기록이 없음")):
            frame=ttk.Frame(win,padding=8); frame.pack(fill="both",expand=True)
            ttk.Label(frame,text=label,font=("Segoe UI",10,"bold")).pack(anchor="w")
            box=tk.Text(frame,height=5,wrap="none"); box.pack(fill="both",expand=True)
            box.insert("1.0",value); box.configure(state="disabled")

    def limits(self):
        if not self.selected:return
        win=tk.Toplevel(self.root); win.title("문제별 제한값")
        entries={}
        for label,key,default in (("시간 제한(초)","time",2.0),("메모리 제한(MiB)","memory",256),
            ("출력 제한(MiB)","output",16)):
            row=ttk.Frame(win,padding=7); row.pack(fill="x")
            ttk.Label(row,text=label,width=20).pack(side="left")
            entry=ttk.Entry(row); entry.insert(0,str(self.db.setting(f"{self.selected}:{key}",default)))
            entry.pack(side="left",fill="x",expand=True); entries[key]=entry
        def save():
            try:
                values={k:float(e.get()) for k,e in entries.items()}
                if not all(math.isfinite(v) for v in values.values()): raise ValueError("유한한 숫자를 입력해야 해.")
                if not .05<=values["time"]<=60: raise ValueError("시간 제한은 0.05~60초")
                if not 32<=values["memory"]<=8192: raise ValueError("메모리 제한은 32~8192 MiB")
                if not 1<=values["output"]<=128: raise ValueError("출력 제한은 1~128 MiB")
                self.db.set_setting(f"{self.selected}:time",values["time"])
                self.db.set_setting(f"{self.selected}:memory",int(values["memory"]))
                self.db.set_setting(f"{self.selected}:output",int(values["output"]))
                win.destroy()
            except Exception as exc: messagebox.showerror("입력 오류",str(exc))
        ttk.Button(win,text="저장",command=save).pack(pady=8)

    def prepare_boj_submission(self):
        if not self.selected:return
        pid=self.selected
        code=self.code.get("1.0","end-1c")
        if not code.strip():
            messagebox.showwarning("BOJ 제출","제출할 풀이 코드가 비어 있어.")
            return
        if not messagebox.askyesno(
            "BOJ 제출 확인",
            f"{pid}번 문제의 제출 양식을 준비할까?\\n\\n"
            "BOJ 로그인은 공식 브라우저 화면에서 직접 진행하고, "
            "최종 제출 버튼도 직접 눌러야 해."
        ):
            return
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(code)
                self.root.update()
                webbrowser.open(f"https://www.acmicpc.net/submit/{pid}")
                self.status.set(
                    "코드를 복사하고 BOJ 제출 페이지를 열었어. "
                    "Playwright가 설치되면 양식 자동 입력도 사용할 수 있어."
                )
                return
            except Exception as exc:
                messagebox.showerror("BOJ 제출 준비 실패",str(exc))
                return
        self.status.set(f"{pid}: BOJ 브라우저 제출 양식 준비 중...")
        def worker():
            try:
                # The browser stays open until the user closes it.
                prepare_boj_form(
                    pid,code,
                    notify=lambda msg:self.events.put(("boj_prepared",(pid,msg,None)))
                )
            except Exception as exc:
                self.events.put(("boj_prepared",(pid,None,str(exc))))
        threading.Thread(target=worker,daemon=True).start()

    def save_and_grade(self):
        if not self.selected:return
        p=self.db.problem(self.selected); code=self.code.get("1.0","end-1c")
        try:
            index=write_notebook_solution(p,code)
            self.db.update_code(self.selected,code,index); self.code.edit_modified(False)
            self.publishable_hashes[self.selected]=digest(code)
            self.status.set(f'{self.selected}: 노트북 저장 완료')
        except Exception as exc:
            messagebox.showerror("노트북 저장 실패",str(exc)); return
        self.grade(self.selected,code)

    def grade(self,pid=None,code=None):
        pid=pid or self.selected
        if not pid:return
        p=self.db.problem(pid)
        if not p:return
        code=code if code is not None else self.code.get("1.0","end-1c")
        cases=self.db.cases(pid)
        tl=float(self.db.setting(f"{pid}:time",2.0)); mm=int(self.db.setting(f"{pid}:memory",256))
        om=int(self.db.setting(f"{pid}:output",16)); strict=self.strict.get()
        self.status.set(f"{pid} 채점 중...")
        def worker():
            self.events.put(("graded",(pid,judge(code,cases,tl,mm,om,strict),code)))
        threading.Thread(target=worker,daemon=True).start()

    def grade_all(self):
        if self.batch_running:
            messagebox.showinfo("전체 채점","이미 전체 채점이 진행 중이야."); return
        problems=self.db.problems()
        if not problems:
            messagebox.showinfo("전체 채점","먼저 노트북 폴더나 ZIP을 불러와."); return
        self.batch_running=True; strict=self.strict.get()
        self.status.set(f"전체 채점 준비: {len(problems)}개")
        def worker():
            try:
                for index,p in enumerate(problems,1):
                    pid=p["id"]; cases=self.db.cases(pid)
                    result=judge(p["code"] or "",cases,
                        float(self.db.setting(f"{pid}:time",2.0)),
                        int(self.db.setting(f"{pid}:memory",256)),
                    int(self.db.setting(f"{pid}:output",16)),strict)
                    self.events.put(("graded",(pid,result,p["code"] or "")))
                    self.events.put(("batch_progress",(index,len(problems),pid)))
            finally:
                self.events.put(("batch_done",None))
        threading.Thread(target=worker,daemon=True).start()

    def load_bundled_data(self):
        """Load BOJ_Study if present; otherwise extract the bundled ZIP once."""
        base=Path(__file__).resolve().parent
        notebook_dir=base/"BOJ_Study"
        archive=base/"BOJ-Study-full.zip"
        supplement = base / "BOJ-Study-Step-05"
        if notebook_dir.is_dir():
            added = merge_official_step5(supplement, notebook_dir)
            if added:
                self.status.set(f"공식 5단계 문자열 문제 {added}개 추가")
            self.load_path(notebook_dir)
        elif archive.is_file():
            self.load_zip_path(archive,destination=notebook_dir)
        else:
            self.status.set("노트북 자료 없음: ZIP 불러오기를 눌러 자료를 선택해.")

    def load_folder(self):
        folder=filedialog.askdirectory(title="BOJ Notebook 폴더 선택")
        if folder:self.load_path(Path(folder))

    def load_zip(self):
        filename=filedialog.askopenfilename(filetypes=[("ZIP","*.zip")])
        if filename:self.load_zip_path(Path(filename))

    def load_zip_path(self,filename,destination=None):
        filename=Path(filename)
        def worker():
            try:
                extracted,errors=import_zip(filename)
                dest=extracted
                if destination is not None:
                    target=Path(destination)
                    target.parent.mkdir(parents=True,exist_ok=True)
                    if target.exists():
                        raise FileExistsError(f"대상 폴더가 이미 존재함: {target}")
                    shutil.move(str(extracted),str(target))
                    dest=target
                    supplement=Path(__file__).resolve().parent/"BOJ-Study-Step-05"
                    merge_official_step5(supplement,dest)
                found,scan_errors=scan(dest)
                self.events.put(("scan",(found,errors+scan_errors,dest)))
            except Exception as exc:self.events.put(("fatal",str(exc)))
        self.status.set(f"ZIP 압축 해제 및 Notebook 탐색 중: {filename.name}")
        threading.Thread(target=worker,daemon=True).start()

    def load_path(self,path):
        self.status.set("Notebook 탐색 중...")
        def worker():
            try:
                found,errors=scan(path); self.events.put(("scan",(found,errors,path)))
            except Exception as exc:self.events.put(("fatal",str(exc)))
        threading.Thread(target=worker,daemon=True).start()

    def start_watch(self,path):
        if self.watcher:
            self.watcher.stop(); self.watcher.join(timeout=.4)
        self.watcher=Watcher(path,self.events); self.watcher.start()

    def process_events(self):
        try:
            while True:
                kind,data=self.events.get_nowait()
                if kind=="scan":
                    found,errors,path=data
                    for p in found:self.db.put_problem(p)
                    self.root_path=Path(path); self.start_watch(path); self.refresh()
                    self.status.set(f"불러오기 완료: {len(found)}개 문제 · 확인 필요 {len(errors)}개 · 감시 중")
                    if errors:
                        messagebox.showwarning("일부 파일 확인 필요",
                            f"{len(errors)}개 항목을 건너뛰거나 중복 처리했어.\n"+
                            "\n".join(f"{p}: {e}" for p,e in errors[:12]))
                elif kind=="changed":
                    p=data; old=self.db.problem(p["id"])
                    if old and old["hash"]!=p["hash"]:
                        self.publishable_hashes[p["id"]]=p["hash"]
                        self.db.update_code(p["id"],p["code"],p.get("cell_index")); self.refresh()
                        if self.selected==p["id"] and not self.code.edit_modified():
                            self.code.delete("1.0","end"); self.code.insert("1.0",p["code"])
                            self.code.edit_modified(False)
                        self.status.set(f'{p["id"]}: 외부 노트북 변경 감지')
                        if self.auto.get(): self.grade(p["id"],p["code"])
                    elif not old:self.db.put_problem(p); self.refresh()
                elif kind=="graded":
                    pid,(v,detail,elapsed,rows),code=data
                    self.db.update_code(pid,code); self.db.record(pid,v,detail,elapsed,rows); self.refresh()
                    # Never publish an untested or failing notebook. Only the exact
                    # saved version that earned AC is eligible for GitHub sync.
                    if (should_publish(
                        v,self.git_sync.get(),self.publishable_hashes.get(pid),code
                    ) and pid not in self.publishing):
                        self.publishing.add(pid)
                        def publish(target_id=pid,target_path=self.db.problem(pid)["path"]):
                            try:
                                result=git_publish_notebook(Path(target_path),target_id)
                                self.events.put(("published",(target_id,result,None)))
                            except Exception as exc:
                                self.events.put(("published",(target_id,None,str(exc))))
                        threading.Thread(target=publish,daemon=True).start()
                    if self.selected==pid:
                        self.result.set(f"{v} · {detail} · {elapsed:.3f}s")
                        self.refresh_cases(); self.refresh_history()
                    self.status.set(f"{pid}: {v}")
                elif kind=="boj_prepared":
                    pid,msg,error=data
                    if error:
                        self.status.set(f"{pid}: BOJ 제출 양식 준비 실패")
                        messagebox.showwarning("BOJ 제출 준비",error)
                    else:
                        self.status.set(f"{pid}: BOJ 제출 양식 준비 완료")
                        messagebox.showinfo("BOJ 제출 준비",msg)
                elif kind=="self_test_done":
                    code,output=data
                    self.self_test_running=False
                    self.status.set("자가 진단 통과" if code==0 else "자가 진단 실패")
                    win=tk.Toplevel(self.root); win.title("REA 자가 진단 결과"); win.geometry("850x560")
                    ttk.Label(win,text=("모든 테스트 통과" if code==0 else f"테스트 실패 · 종료 코드 {code}"),
                        font=("Segoe UI",12,"bold")).pack(anchor="w",padx=10,pady=8)
                    box=tk.Text(win,wrap="word"); box.pack(fill="both",expand=True,padx=10,pady=5)
                    box.insert("1.0",output or "(출력 없음)"); box.configure(state="disabled")
                    ttk.Button(win,text="닫기",command=win.destroy).pack(anchor="e",padx=10,pady=8)
                elif kind=="problem_search":
                    found,error=data
                    win=getattr(self,"problem_search_window",None)
                    tree=getattr(self,"problem_search_tree",None)
                    if win is not None and win.winfo_exists() and tree is not None:
                        for item in tree.get_children(): tree.delete(item)
                        self.problem_search_results=found
                        if error:
                            self.problem_search_status.set("검색 실패")
                            messagebox.showwarning("BOJ 문제 검색",error,parent=win)
                        else:
                            for p in found:
                                level=(f"레벨 {p['level']}" if p["level"] else "미분류")
                                tree.insert("","end",iid=p["id"],values=(p["id"],p["title"],level))
                            self.problem_search_status.set(f"검색 결과 {len(found)}개" if found else "검색 결과가 없어.")
                elif kind=="samples_imported":
                    pid,pairs,error=data
                    if error:
                        self.status.set(f"{pid}: 공개 예제 가져오기 실패")
                        messagebox.showwarning("BOJ 공개 예제",error)
                    elif self.db.problem(pid):
                        for name,inp,out in pairs:
                            self.db.add_case(pid,name,inp,out)
                        if self.selected==pid:self.refresh_cases()
                        self.status.set(f"{pid}: 공개 예제 {len(pairs)}개 가져옴")
                elif kind=="published":
                    pid,result,error=data
                    self.publishing.discard(pid)
                    if error:
                        self.status.set(f"{pid}: GitHub 반영 실패")
                        messagebox.showwarning("GitHub 원격 반영 실패",error)
                    else:self.status.set(f"{pid}: {result}")
                elif kind=="batch_progress":
                    i,total,pid=data; self.status.set(f"전체 채점 중 {i}/{total} · {pid}")
                elif kind=="batch_done":
                    self.batch_running=False; self.status.set("전체 채점 완료")
                elif kind=="watch_error":self.status.set("감시 오류: "+str(data))
                elif kind=="fatal":
                    messagebox.showerror("오류",str(data)); self.status.set("오류")
        except queue.Empty:pass
        self.root.after(150,self.process_events)

    def close(self):
        if self.watcher:
            self.watcher.stop(); self.watcher.join(timeout=.5)
        self.db.close(); self.root.destroy()

    def run(self):
        self.root.mainloop()

def main():
    # Keep Korean diagnostics readable on Windows terminals that default to cp1252/cp949.
    for stream in (sys.stdout,sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8",errors="replace")
        except (AttributeError,OSError):
            pass
    parser=argparse.ArgumentParser(description=f"{APP} — {FULL_NAME}")
    parser.add_argument("--self-test",action="store_true",help="Run local judge smoke tests")
    parser.add_argument("--scan",type=Path,help="Scan a notebook folder without opening GUI")
    parser.add_argument("--version",action="version",version=f"{APP} {VERSION}")
    args=parser.parse_args()
    if args.self_test: raise SystemExit(0 if self_test() else 1)
    if args.scan:
        try:
            found,errors=scan(args.scan)
            print(f"Found {len(found)} unique problem notebooks; {len(errors)} warnings/errors.")
            for p in found: print(f'{p["id"]}\\t{p["title"]}\\t{p["path"]}')
            for path,message in errors: print(f"WARNING\\t{path}\\t{message}",file=sys.stderr)
            raise SystemExit(0 if found else 1)
        except Exception as exc:
            print(f"Scan failed: {exc}",file=sys.stderr); raise SystemExit(2)
    try: REAWindow().run()
    except tk.TclError as exc:
        print("Tkinter GUI를 시작할 수 없어:",exc,file=sys.stderr); raise SystemExit(2)


if __name__=="__main__":
    main()
