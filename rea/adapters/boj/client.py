import re
import time
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from rea.core.models import Collection, Problem, Step


BASE_URL = "https://www.acmicpc.net"
STEP_RE = re.compile(r"^/step/(\d+)/?$")
PROBLEM_RE = re.compile(r"^/problem/(\d+)/?$")


class BojClient:
    def __init__(self, delay: float = 1.5, timeout: float = 15.0,
                 user_agent: str = "PersonalStudy-REA/0.1 (educational use)"):
        self.delay = max(0.5, delay)
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": user_agent})
        self._last_request = 0.0

    def _get_soup(self, path: str) -> BeautifulSoup:
        wait = self.delay - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        response = self.session.get(
            urljoin(BASE_URL, path), timeout=self.timeout
        )
        self._last_request = time.monotonic()
        response.raise_for_status()
        return BeautifulSoup(response.text, "html.parser")

    @staticmethod
    def _clean(text: str) -> str:
        return " ".join(text.split())

    def list_steps(self) -> list[tuple[int, str, str]]:
        soup = self._get_soup("/step")
        found: dict[int, tuple[int, str, str]] = {}
        for anchor in soup.select("a[href]"):
            href = anchor.get("href", "")
            match = STEP_RE.match(href)
            title = self._clean(anchor.get_text(" ", strip=True))
            if match and title:
                step_id = int(match.group(1))
                found[step_id] = (
                    step_id, title, urljoin(BASE_URL, href)
                )
        return [found[key] for key in sorted(found)]

    def list_problems(self, step_id: int, step_title: str,
                      step_url: str) -> list[Problem]:
        soup = self._get_soup(f"/step/{step_id}")
        found: dict[int, Problem] = {}
        for anchor in soup.select("a[href]"):
            href = anchor.get("href", "")
            match = PROBLEM_RE.match(href)
            title = self._clean(anchor.get_text(" ", strip=True))
            if not match:
                continue
            problem_id = int(match.group(1))
            if not title:
                title = f"문제 {problem_id}"
            found[problem_id] = Problem(
                problem_id=problem_id,
                title=title,
                url=urljoin(BASE_URL, href),
                step_id=step_id,
                step_title=step_title,
            )
        return [found[key] for key in sorted(found)]

    def collect(self, max_steps: int | None = None,
                max_problems: int | None = None) -> Collection:
        warnings: list[str] = []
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

        return Collection(source="boj", steps=steps, warnings=warnings)
