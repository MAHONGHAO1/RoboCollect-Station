"""MCP server subpackage exposing RoboCollect Station to AI Agents over stdio."""

from __future__ import annotations

from .server import create_mcp_server, run_mcp_server

__all__ = ["create_mcp_server", "run_mcp_server"]
