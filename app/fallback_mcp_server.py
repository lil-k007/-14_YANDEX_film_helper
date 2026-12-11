"""Офлайн MCP-fallback: отдаёт только свежую локальную проверку."""

import json

from mcp.server.fastmcp import FastMCP

from app.availability_cache import lookup_cached

mcp = FastMCP("film-helper-availability-fallback")


@mcp.tool()
def lookup_availability(film_id: str) -> str:
    """Ищет свежий статус в локальном кэше; при отсутствии возвращает unknown."""
    return json.dumps(lookup_cached(film_id), ensure_ascii=False)


if __name__ == "__main__":
    mcp.run()
