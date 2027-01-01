"""Tests for automatic check-in question lifecycle operations."""

import asyncio
from unittest.mock import MagicMock, Mock, patch

import basecamp_fastmcp
from basecamp_client import BasecampClient
from mcp_server_cli import MCPServer


def test_question_client_uses_documented_routes_and_payloads():
    client = BasecampClient.__new__(BasecampClient)
    detail = MagicMock(status_code=200)
    detail.json.return_value = {"id": "1001"}
    created = MagicMock(status_code=201)
    created.json.return_value = {"id": "1001"}
    updated = MagicMock(status_code=200)
    updated.json.return_value = {"id": "1001", "paused": False}

    schedule = {"frequency": "every_day", "time_of_day": "9:00am", "days": ["1"]}
    with patch.object(client, "post", side_effect=[created, updated]) as post:
        assert client.create_question("801", "Daily update", schedule)["id"] == "1001"
        assert client.pause_question("1001")["paused"] is False
    with patch.object(client, "put", side_effect=[updated, updated]) as put:
        assert client.update_question("1001", title="Weekly update")["id"] == "1001"
        assert client.update_question_notification_settings(
            "1001", responding=True, subscribed=False
        )["id"] == "1001"
    with patch.object(client, "delete", return_value=updated) as delete:
        assert client.resume_question("1001")["paused"] is False
    with patch.object(client, "get", return_value=detail) as get:
        assert client.get_question("101", "1001")["id"] == "1001"

    post.assert_any_call(
        "questionnaires/801/questions.json",
        {"question": {"title": "Daily update", "schedule": schedule}},
    )
    post.assert_any_call("questions/1001/pause.json")
    assert put.call_args_list[0].args == (
        "questions/1001.json", {"question": {"title": "Weekly update"}}
    )
    assert put.call_args_list[1].args == (
        "questions/1001/notification_settings.json",
        {"responding": True, "subscribed": False},
    )
    delete.assert_called_once_with("questions/1001/pause.json")
    get.assert_called_once_with("buckets/101/questions/1001.json")


def test_question_client_validates_mutations():
    client = BasecampClient.__new__(BasecampClient)
    for call in (
        lambda: client.create_question("901", "", {}),
        lambda: client.create_question("901", "Question", {}),
        lambda: client.update_question("1001"),
        lambda: client.update_question_notification_settings("1001"),
        lambda: client.update_question_notification_settings("1001", responding="yes"),
    ):
        try:
            call()
        except ValueError:
            pass
        else:
            raise AssertionError("invalid question mutation was accepted")


def test_question_answerers_use_flat_route_and_limit():
    client = BasecampClient.__new__(BasecampClient)
    with patch.object(client, "_get_paginated_collection", return_value=[{"id": "501"}]) as collect:
        assert client.get_question_answerers("1001", 10) == [{"id": "501"}]
    collect.assert_called_once_with(
        "questions/1001/answers/by.json", limit=10
    )


def test_question_management_tools_are_registered_and_return_structured_results():
    expected = {
        "create_question", "update_question", "pause_question", "resume_question",
        "update_question_notification_settings", "get_question_answerers",
    }
    fastmcp_names = set(basecamp_fastmcp.registered_tools())
    cli_names = {tool["name"] for tool in MCPServer().tools}
    assert expected <= fastmcp_names
    assert fastmcp_names == cli_names

    client = Mock()
    client.create_question.return_value = {"id": "1001"}
    client.pause_question.return_value = {"paused": True}
    client.get_question_answerers.return_value = [{"id": "501"}]
    client.update_question_notification_settings.return_value = {"responding": True}

    async def run():
        with patch.object(basecamp_fastmcp, "_get_basecamp_client", return_value=client):
            return (
                await basecamp_fastmcp.create_question("901", "Daily", {"frequency": "every_day"}),
                await basecamp_fastmcp.pause_question("1001"),
                await basecamp_fastmcp.update_question_notification_settings(
                    "1001", responding=True
                ),
                await basecamp_fastmcp.get_question_answerers("1001"),
            )

    created, paused, settings, answerers = asyncio.run(run())
    assert created["status"] == "success" and created["question"]["id"] == "1001"
    assert paused == {
        "status": "success", "question": {"paused": True}, "message": "Question paused"
    }
    assert settings == {"status": "success", "settings": {"responding": True}}
    client.update_question_notification_settings.assert_called_once_with(
        "1001", True, None
    )
    assert answerers == {
        "status": "success", "answerers": [{"id": "501"}], "count": 1
    }


def test_create_question_sends_respondents_at_top_level():
    client = BasecampClient.__new__(BasecampClient)
    created = MagicMock(status_code=201)
    created.json.return_value = {"id": "1001"}
    schedule = {"frequency": "every_week", "time_of_day": "9:00am", "days": ["1"]}

    with patch.object(client, "post", return_value=created) as post:
        client.create_question("901", "Weekly?", schedule, respondents=[101, "102"])

    post.assert_called_once_with(
        "questionnaires/901/questions.json",
        {"question": {"title": "Weekly?", "schedule": schedule}, "respondents": ["101", "102"]},
    )


def test_create_question_tool_passes_respondents_and_rejects_non_lists():
    client = Mock()
    client.create_question.return_value = {"id": "1001"}

    async def run():
        with patch.object(basecamp_fastmcp, "_get_basecamp_client", return_value=client):
            ok = await basecamp_fastmcp.create_question(
                "901", "Daily", {"frequency": "every_day"}, None, ["101"]
            )
            bad = await basecamp_fastmcp.create_question(
                "901", "Daily", {"frequency": "every_day"}, None, "101"
            )
            return ok, bad

    ok, bad = asyncio.run(run())
    assert ok["status"] == "success"
    client.create_question.assert_called_once_with(
        "901", "Daily", {"frequency": "every_day"}, None, ["101"]
    )
    assert bad["error"] == "Invalid input"
