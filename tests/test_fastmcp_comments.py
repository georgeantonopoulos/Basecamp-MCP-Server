"""Tests for the FastMCP comment tools."""

import asyncio
import inspect
from unittest.mock import Mock, patch

import basecamp_fastmcp


def run_tool(tool, *args):
    return asyncio.run(tool(*args))


def test_comment_tools_are_registered_with_expected_signatures():
    tools = basecamp_fastmcp.registered_tools()

    assert {"get_comment", "update_comment", "delete_comment"} <= set(tools)
    assert list(inspect.signature(tools["get_comment"].fn).parameters) == [
        "comment_id",
        "project_id",
    ]
    assert list(inspect.signature(tools["update_comment"].fn).parameters) == [
        "comment_id",
        "project_id",
        "content",
    ]
    assert list(inspect.signature(tools["delete_comment"].fn).parameters) == [
        "comment_id",
        "project_id",
    ]


@patch("basecamp_fastmcp._get_basecamp_client")
def test_get_comment_returns_compatibility_shape(mock_get_client):
    client = Mock()
    client.get_comment.return_value = {"id": "1401", "content": "Hello"}
    mock_get_client.return_value = client

    result = run_tool(basecamp_fastmcp.get_comment, "1401", "101")

    assert result == {
        "status": "success",
        "comment": {"id": "1401", "content": "Hello"},
    }
    client.get_comment.assert_called_once_with("1401", "101")


@patch("basecamp_fastmcp._get_basecamp_client")
def test_update_comment_returns_compatibility_shape(mock_get_client):
    client = Mock()
    client.update_comment.return_value = {"id": "1401", "content": "Updated"}
    mock_get_client.return_value = client

    result = run_tool(
        basecamp_fastmcp.update_comment,
        "1401",
        "101",
        "Updated",
    )

    assert result == {
        "status": "success",
        "comment": {"id": "1401", "content": "Updated"},
        "message": "Comment updated successfully",
    }
    client.update_comment.assert_called_once_with("1401", "101", "Updated")


@patch("basecamp_fastmcp._get_basecamp_client")
def test_delete_comment_returns_compatibility_shape(mock_get_client):
    client = Mock()
    client.delete_comment.return_value = True
    mock_get_client.return_value = client

    result = run_tool(basecamp_fastmcp.delete_comment, "1401", "101")

    assert result == {
        "status": "success",
        "message": "Comment deleted successfully",
    }
    client.delete_comment.assert_called_once_with("1401", "101")


@patch("basecamp_fastmcp._get_basecamp_client")
def test_comment_tools_return_execution_errors(mock_get_client):
    client = Mock()
    client.get_comment.side_effect = RuntimeError("boom")
    mock_get_client.return_value = client

    result = run_tool(basecamp_fastmcp.get_comment, "1401", "101")

    assert result == {"error": "Execution error", "message": "boom"}


def test_delete_comment_trashes_through_recording_status_route():
    """Basecamp has no DELETE for comments (live 404); trashing is the documented route."""
    from unittest.mock import MagicMock
    from basecamp_client import BasecampClient

    client = BasecampClient.__new__(BasecampClient)
    with patch.object(client, "put", return_value=MagicMock(status_code=204)) as put, \
            patch.object(client, "delete") as delete:
        assert client.delete_comment("1401", "101") is True

    put.assert_called_once_with("buckets/101/recordings/1401/status/trashed.json")
    delete.assert_not_called()
