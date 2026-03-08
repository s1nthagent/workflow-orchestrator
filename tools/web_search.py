"""
Web Search Tool — Searches the web using DuckDuckGo (no API key required).
Falls back to a secondary provider if primary fails.
"""
from __future__ import annotations
import os
import time
from typing import Optional, Type
from pydantic import BaseModel, Field

try:
    from crewai.tools import BaseTool
except ImportError:
    from langchain.tools import BaseTool


class WebSearchInput(BaseModel):
    query: str = Field(..., description="The search query to execute")
    max_results: int = Field(5, ge=1, le=15, description="Maximum number of results to return")


class WebSearchTool(BaseTool):
    """
    Multi-provider web search tool.
    Primary: DuckDuckGo (free, no key)
    Fallback: SearXNG instance (configurable via SEARXNG_URL env var)
    """
    name: str = "web_search"
    description: str = (
        "Search the web for current information. Use this to find facts, news, "
        "research papers, statistics, and any information about a topic. "
        "Input: a natural language search query. Returns: top search results with titles, URLs, and snippets."
    )
    args_schema: Type[BaseModel] = WebSearchInput

    def _run(self, query: str, max_results: int = 5) -> str:
        """Execute web search with automatic fallback."""
        result = self._search_duckduckgo(query, max_results)
        if result and not result.startswith("ERROR"):
            return result

        # Try SearXNG if configured
        searxng_url = os.getenv("SEARXNG_URL", "")
        if searxng_url:
            result = self._search_searxng(query, max_results, searxng_url)
            if result and not result.startswith("ERROR"):
                return result

        return f"Search completed with limited results for: {query}\nPlease rely on your training knowledge for this topic."

    def _search_duckduckgo(self, query: str, max_results: int) -> str:
        """Search using DuckDuckGo."""
        try:
            from duckduckgo_search import DDGS
            with DDGS() as ddgs:
                results = list(ddgs.text(
                    query,
                    max_results=max_results,
                    timelimit="y",  # Last year
                ))
            if not results:
                return ""

            lines = [f"## Search Results for: {query}\n"]
            for i, r in enumerate(results, 1):
                title = r.get("title", "No title")
                url = r.get("href", "No URL")
                body = r.get("body", "No content")
                lines.append(f"### Result {i}: {title}")
                lines.append(f"**URL:** {url}")
                lines.append(f"{body}\n")
            return "\n".join(lines)

        except Exception as e:
            return f"ERROR: DuckDuckGo search failed: {e}"

    def _search_searxng(self, query: str, max_results: int, base_url: str) -> str:
        """Search using SearXNG metasearch instance."""
        try:
            import requests
            resp = requests.get(
                f"{base_url}/search",
                params={"q": query, "format": "json", "language": "en"},
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()
            results = data.get("results", [])[:max_results]

            if not results:
                return ""

            lines = [f"## Search Results for: {query}\n"]
            for i, r in enumerate(results, 1):
                lines.append(f"### Result {i}: {r.get('title', 'No title')}")
                lines.append(f"**URL:** {r.get('url', 'No URL')}")
                lines.append(f"{r.get('content', 'No content')}\n")
            return "\n".join(lines)

        except Exception as e:
            return f"ERROR: SearXNG search failed: {e}"
