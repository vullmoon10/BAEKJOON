from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True)
class Problem:
    problem_id: int
    title: str
    url: str
    step_id: int
    step_title: str
    source: str = "boj"
    description: str = ""
    existing_solution_paths: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class Step:
    step_id: int
    title: str
    url: str
    problems: list[Problem] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "step_id": self.step_id,
            "title": self.title,
            "url": self.url,
            "problems": [problem.to_dict() for problem in self.problems],
        }


@dataclass(slots=True)
class Collection:
    source: str
    steps: list[Step]
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "steps": [step.to_dict() for step in self.steps],
            "problem_count": sum(len(step.problems) for step in self.steps),
            "warnings": self.warnings,
        }
