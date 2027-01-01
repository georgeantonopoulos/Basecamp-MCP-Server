"""Tests for automatic check-ins reads and compatibility responses."""

import asyncio
from unittest.mock import MagicMock, Mock, patch

import basecamp_fastmcp
from basecamp_client import BasecampClient
from mcp_server_cli import MCPServer


def test_checkin_client_resolves_questionnaire_and_paginates_questions():
    client = BasecampClient.__new__(BasecampClient)
    client.get_project = MagicMock(
        return_value={"dock": [{"name": "questionnaire", "id": "801"}]}
    )
    client._get_paginated_collection = MagicMock(return_value=[{"id": "1001"}])

    assert client.get_questions("101") == [{"id": "1001"}]
    client._get_paginated_collection.assert_called_once_with(
        "buckets/101/questionnaires/801/questions.json"
    )


def test_checkin_client_uses_documented_detail_endpoints():
    client = BasecampClient.__new__(BasecampClient)
    response = MagicMock(status_code=200)
    response.json.return_value = {"id": "detail-1"}

    with patch.object(client, "get", return_value=response) as get:
        assert client.get_questionnaire("101", "801") == {"id": "detail-1"}
        assert client.get_question("101", "1001") == {"id": "detail-1"}
        assert client.get_question_answer("101", "3001") == {"id": "detail-1"}

    assert [call.args[0] for call in get.call_args_list] == [
        "buckets/101/questionnaires/801.json",
        "buckets/101/questions/1001.json",
        "buckets/101/question_answers/3001.json",
    ]


def test_checkin_tools_are_registered_in_both_servers():
    fastmcp_names = set(basecamp_fastmcp.registered_tools())
    cli_names = {tool["name"] for tool in MCPServer().tools}

    assert {
        "get_daily_check_ins",
        "get_questionnaire",
        "get_questions",
        "get_question",
        "get_question_answers",
        "get_question_answer",
    } <= fastmcp_names
    assert fastmcp_names == cli_names


def test_checkin_tools_return_accurate_shapes_and_preserve_alias():
    client = Mock()
    client.get_daily_check_ins.return_value = [{"id": "1001"}]
    client.get_question_answers.return_value = [{"id": "3001"}]
    client.get_questionnaire.return_value = {"id": "801"}
    client.get_questions.return_value = [{"id": "1001"}]
    client.get_question.return_value = {"id": "1001"}
    client.get_question_answer.return_value = {"id": "3001"}

    async def run():
        with patch.object(basecamp_fastmcp, "_get_basecamp_client", return_value=client):
            return (
                await basecamp_fastmcp.get_daily_check_ins("101"),
                await basecamp_fastmcp.get_question_answers("101", "1001"),
                await basecamp_fastmcp.get_questionnaire("101"),
                await basecamp_fastmcp.get_questions("101"),
                await basecamp_fastmcp.get_question("101", "1001"),
                await basecamp_fastmcp.get_question_answer("101", "3001"),
            )

    daily, answers, questionnaire, questions, question, answer = asyncio.run(run())
    assert daily["questions"] == daily["campfire_lines"] == [{"id": "1001"}]
    assert answers["answers"] == answers["campfire_lines"] == [{"id": "3001"}]
    assert questionnaire == {"status": "success", "questionnaire": {"id": "801"}}
    assert questions == {"status": "success", "questions": [{"id": "1001"}], "count": 1}
    assert question == {"status": "success", "question": {"id": "1001"}}
    assert answer == {"status": "success", "answer": {"id": "3001"}}
