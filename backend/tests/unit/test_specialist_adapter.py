import pytest
from pydantic import ValidationError

from app.agents.adapters.base import SpecialistAgent, SpecialistInput, SpecialistOutput


class EchoSpecialist:
    name = "echo"

    async def run(self, request: SpecialistInput) -> SpecialistOutput:
        return SpecialistOutput(data={"echo": request.task}, sources=["test"])


async def test_any_class_with_name_and_run_satisfies_the_protocol():
    agent = EchoSpecialist()
    assert isinstance(agent, SpecialistAgent)
    out = await agent.run(SpecialistInput(task="research Lisbon"))
    assert out.data == {"echo": "research Lisbon"}


def test_input_is_validated():
    with pytest.raises(ValidationError):
        SpecialistInput(task="")
    with pytest.raises(ValidationError):
        SpecialistInput(task="x" * 2001)


def test_object_missing_run_is_not_a_specialist():
    class Bad:
        name = "bad"
    assert not isinstance(Bad(), SpecialistAgent)
