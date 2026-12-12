"""The read-only door to v3's record for an AI assistant (decision D-38, 6 December 2026).

    tools.py    the tools: each one READS the record of v3 (never v1 or v2) through the same queries as the screens
    prompts.py  the rules an assistant is given (proof, completeness, law) - shared by /mcp and Ask ALIP
    oauth.py    sign-in of an assistant to /mcp (OAuth 2.1 + PKCE), with v3's own users and passwords
    server.py   /mcp: the Model Context Protocol over Streamable HTTP (JSON-RPC 2.0)

Ask ALIP (app/assistant) uses the same tools, with the case of its conversation pinned by the server.
"""
