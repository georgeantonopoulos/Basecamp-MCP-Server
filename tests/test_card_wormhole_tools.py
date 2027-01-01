"""Tests for cross-project card-table wormholes and moves."""

import asyncio
from unittest.mock import MagicMock, Mock, patch

import basecamp_fastmcp
from basecamp_client import BasecampClient
from mcp_server_cli import MCPServer


def test_move_card_supports_optional_position_without_breaking_basic_move():
    client = BasecampClient.__new__(BasecampClient)
    response = MagicMock(status_code=204)
    with patch.object(client, "post", return_value=response) as post:
        assert client.move_card("101", "3201", "4001") is True
        assert client.move_card("101", "3201", "4001", 2) is True
    assert post.call_args_list[0].args == (
        "buckets/101/card_tables/cards/3201/moves.json",
        {"column_id": "4001"},
    )
    assert post.call_args_list[1].args == (
        "buckets/101/card_tables/cards/3201/moves.json",
        {"column_id": "4001", "position": 2},
    )


def test_wormhole_client_uses_documented_routes_and_payloads():
    client = BasecampClient.__new__(BasecampClient)
    created = MagicMock(status_code=201)
    created.json.return_value = {"id": "4201"}
    updated = MagicMock(status_code=200)
    updated.json.return_value = {"id": "4201"}
    deleted = MagicMock(status_code=204)
    with patch.object(client, "post", return_value=created) as post:
        assert client.create_card_table_wormhole(
            "101", "3701", "4002"
        )["id"] == "4201"
    with patch.object(client, "put", return_value=updated) as put:
        assert client.update_card_table_wormhole(
            "101", "4201", "4003"
        )["id"] == "4201"
    with patch.object(client, "delete", return_value=deleted) as delete:
        assert client.delete_card_table_wormhole("101", "4201") is True

    post.assert_called_once_with(
        "buckets/101/card_tables/3701/wormholes.json",
        {"destination_recording_id": "4002"},
    )
    put.assert_called_once_with(
        "buckets/101/card_tables/wormholes/4201.json",
        {"destination_recording_id": "4003"},
    )
    delete.assert_called_once_with(
        "buckets/101/card_tables/wormholes/4201.json"
    )


def test_wormhole_tools_are_registered_and_structured():
    expected = {
        "create_card_table_wormhole",
        "update_card_table_wormhole",
        "delete_card_table_wormhole",
    }
    fastmcp_names = set(basecamp_fastmcp.registered_tools())
    cli_names = {tool["name"] for tool in MCPServer().tools}
    assert expected <= fastmcp_names
    assert fastmcp_names == cli_names

    client = Mock()
    client.create_card_table_wormhole.return_value = {"id": "4201"}
    client.move_card.return_value = True

    async def run():
        with patch.object(basecamp_fastmcp, "_get_basecamp_client", return_value=client):
            return (
                await basecamp_fastmcp.create_card_table_wormhole(
                    "101", "3701", "4002"
                ),
                await basecamp_fastmcp.move_card(
                    "101", "3201", "4201", position=1
                ),
            )

    wormhole, moved = asyncio.run(run())
    assert wormhole == {
        "status": "success",
        "wormhole": {"id": "4201"},
        "message": "Wormhole created",
    }
    assert moved == {"status": "success", "message": "Card moved to column 4201"}
