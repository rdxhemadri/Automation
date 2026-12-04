"""Steward's MCP servers, registered in Hermes via ``mcp_servers``.

Each module is a stdio server on a host install and the same tools are served
over HTTP by the daemon (``http.py``) for an agent that has no Steward package
of its own, such as the ``steward-hermes`` container.
"""
