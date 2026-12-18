# syntax=docker/dockerfile:1
# Skills Manager MCP server — stdio transport, zero third-party dependencies.
# Used by Glama (https://glama.ai/mcp/servers/gjh66699/skills-manager) and any
# Docker-based MCP client. The dashboard (hub.py) is not required for MCP.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SKILL_MANAGER_CENTRAL=/data/skills

WORKDIR /app

COPY mcp_server.py hub.py catalog.py sm_lock.py catalog.json ./

# A small demo library so introspection and read-only tools have something to
# report inside the container. Mount your own at /data/skills to use real data.
RUN mkdir -p /data/skills/example-skill /app/backup /app/logs /app/tmp \
    && printf '%s\n' '---' 'name: example-skill' 'description: Demo skill shipped with the container image.' '---' '' '# Example skill' > /data/skills/example-skill/SKILL.md

# MCP servers talk JSON-RPC over stdin/stdout; no port is exposed.
CMD ["python", "mcp_server.py"]
