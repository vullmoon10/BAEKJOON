import re
import time
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from rea.core.models import Collection, Problem, Step


BASE_URL = "https://www.acmicpc.net"
STEP_RE = re.compile(r"^/step/(\d+)/?$")
PROBLEM_RE = re.compile(r"^/problem/(\d+)/?$")


class BojClient:
    def __init__(self, delay: float = 1.5, timeout: float = 15.0,
                 retries: int = 3,
                 user_agent: str = "PersonalStudy-REA/0.1 (educational use)"):
        if delay < 0:
            raise ValueError("delay must be zero or greater")
        if timeout <= 0:
            raise ValueError("timeout must be greater than zero")
        if retries < 0:
            raise ValueError("retries must be zero or greater")

        # Keep a polite minimum interval even when callers request zero delay.
        self.delay = max(0.5, delay)
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": user_agent})
        retry_policy = Retry(
            total=retries,
            connect=retries,
            read=retries,
            status=retries,
            backoff_factor=0.5,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"GET"}),
            respect_retry_after_header=True,
        )
        self.session.mount("https://", HTTPAdapter(max_retries=retry_policy))
        self._last_request = 0.0

    def _get_soup(self, path: str) -> BeautifulSoup:
        wait = self.delay - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        response = self.session.get(urljoin(BASE_URL, path), timeout=self.timeout)
        self._last_request = time.monotonic()
        response.raise_for_status()
        return BeautifulSoup(response.text, "html.parser")

    @staticmethod
    def _clean(text: str) -> str:
        return " ".join(text.split())

    @classmethod
    def parse_steps(cls, soup: BeautifulSoup) -> list[tuple[int, str, str]]:
        found: dict[int, tuple[int, str, str]] = {}
        for anchor in soup.select("a[href]"):
            href = anchor.get("href", "")
            match = STEP_RE.match(href)
            title = cls._clean(anchor.get_text(" ", strip=True))
            if match and title:
                step_id = int(match.group(1))
                found[step_id] = (step_id, title, urljoin(BASE_URL, href))
        return list(found.values())

    @classmethod
    def parse_problems(cls, soup: BeautifulSoup, step_id: int,
                       step_title: str) -> list[Problem]:
        found: dict[int, Problem] = {}
        rows = soup.select("table tr")
        for index, row in enumerate(rows):
            for anchor in row.select("a[href]"):
                href = anchor.get("href", "")
                match = PROBLEM_RE.match(href)
                if not match:
                    continue
                problem_id = int(match.group(1))
                title = cls._clean(anchor.get_text(" ", strip=True))
                if not title:
                    title = f"문제 {problem_id}"

                description = ""
                # BOJ step pages place each problem's short description in
                # the following table row; ignore rows that contain another
                # problem link or navigation controls.
                if index + 1 < len(rows):
                    next_row = rows[index + 1]
                    if not next_row.select_one("a[href]"):
                        description = cls._clean(next_row.get_text(" ", strip=True))

                found[problem_id] = Problem(
                    problem_id=problem_id,
                    title=title,
                    url=urljoin(BASE_URL, href),
                    step_id=step_id,
                    step_title=step_title,
                    description=description,
                )
        return list(found.values())

    def list_steps(self) -> list[tuple[int, str, str]]:
        return self.parse_steps(self._get_soup("/step"))

    def list_problems(self, step_id: int, step_title: str,
                      step_url: str) -> list[Problem]:
        return self.parse_problems(
            self._get_soup(f"/step/{step_id}"), step_id, step_title
        )

    def collect(self, max_steps: int | None = None,
                max_problems: int | None = None) -> Collection:
        if max_steps is not None and max_steps < 0:
            raise ValueError("max_steps must be zero or greater")
        if max_problems is not None and max_problems < 0:
            raise ValueError("max_problems must be zero or greater")
        if max_steps == 0 or max_problems == 0:
            return Collection(source="boj", steps=[])

        step_rows = self.list_steps()
        if max_steps is not None:
            step_rows = step_rows[:max_steps]

        steps: list[Step] = []
        remaining = max_problems
        for step_id, title, url in step_rows:
            problems = self.list_problems(step_id, title, url)
            if remaining is not None:
                problems = problems[:remaining]
                remaining -= len(problems)
            steps.append(Step(step_id, title, url, problems))
            if remaining is not None and remaining <= 0:
                break

        return Collection(source="boj", steps=steps)
