from bs4 import BeautifulSoup

from rea.adapters.boj.client import BojClient, PROBLEM_RE, STEP_RE


def test_step_link_pattern():
    assert STEP_RE.match("/step/12")
    assert STEP_RE.match("/step/12/")
    assert not STEP_RE.match("/problem/1000")


def test_problem_link_pattern():
    assert PROBLEM_RE.match("/problem/1000")
    assert not PROBLEM_RE.match("/step/1")


def test_parse_steps_from_step_index():
    soup = BeautifulSoup(
        '<table><tr><td>1</td><td><a href="/step/1">문법 1. 입출력과 사칙연산</a></td></tr>'
        '<tr><td>2</td><td><a href="/step/2">문법 2. 조건문</a></td></tr></table>',
        "html.parser",
    )
    rows = BojClient.parse_steps(soup)
    assert [row[0] for row in rows] == [1, 2]
    assert rows[0][1] == "문법 1. 입출력과 사칙연산"


def test_parse_problems_and_description_from_step_page():
    soup = BeautifulSoup(
        '<table>'
        '<tr><td>1</td><td>2557</td><td><a href="/problem/2557">Hello World</a></td></tr>'
        '<tr><td colspan="7">Hello World!를 화면에 출력하는 문제</td></tr>'
        '<tr><td>2</td><td>1000</td><td><a href="/problem/1000">A+B</a></td></tr>'
        '<tr><td colspan="7">두 수를 입력받고 합을 출력하는 문제</td></tr>'
        '</table>',
        "html.parser",
    )
    problems = BojClient.parse_problems(soup, 1, "입출력과 사칙연산")
    assert [(p.problem_id, p.title) for p in problems] == [
        (1000, "A+B"), (2557, "Hello World")
    ]
    by_id = {p.problem_id: p for p in problems}
    assert by_id[2557].description == "Hello World!를 화면에 출력하는 문제"
    assert by_id[1000].url == "https://www.acmicpc.net/problem/1000"
