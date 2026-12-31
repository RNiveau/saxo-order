from typing import List
from unittest.mock import AsyncMock, MagicMock

import pytest

from saxo_order.commands import workflow


@pytest.fixture
def steps(mocker) -> List[str]:
    """The steps of a run, in the order they happen."""
    done: List[str] = []

    def _step(name: str, result=None) -> AsyncMock:
        async def _run(*_, **__):
            done.append(name)
            return result

        return AsyncMock(side_effect=_run)

    mocker.patch.object(workflow, "Configuration")
    mocker.patch.object(workflow, "create_notification_service")
    for client in ("SaxoClient", "create_dynamodb_client"):
        mocker.patch.object(workflow, client, return_value=AsyncMock())
    mocker.patch.object(workflow, "load_workflows", _step("load", []))
    mocker.patch.object(
        workflow,
        "AssetCheckService",
        return_value=MagicMock(check_pending_workflows=_step("check")),
    )
    mocker.patch.object(
        workflow, "WorkflowEngine", return_value=MagicMock(run=_step("run"))
    )
    return done


async def test_scheduled_run_checks_the_assets_before_loading(steps):
    await workflow.execute_workflow("config.yml", only_open_markets=True)

    assert steps == ["check", "load", "run"]


async def test_manual_run_does_not_check_the_assets(steps):
    await workflow.execute_workflow("config.yml")

    assert steps == ["load", "run"]
