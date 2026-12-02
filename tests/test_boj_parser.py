from bs4 import BeautifulSoup

from rea.adapters.boj.client import PROBLEM_RE, STEP_RE


def test_step_link_pattern():
    assert STEP_RE.match("/step/12")
    assert STEP_RE.match("/step/12/")
    assert not STEP_RE.match("/problem/1000")


def test_problem_link_pattern():
    assert PROBLEM_RE.match("/problem/1000")
    assert not PROBLEM_RE.match("/step/1")


def test_html_anchor_extraction_basics():
    soup = BeautifulSoup(
        '<a href="/problem/1000">A+B</a><a href="/step/2">조건문</a>',
        "html.parser",
    )
    links = [(a["href"], a.get_text(strip=True)) for a in soup.select("a[href]")]
    assert links == [("/problem/1000", "A+B"), ("/step/2", "조건문")]
