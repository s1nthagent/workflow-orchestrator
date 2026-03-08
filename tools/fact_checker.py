"""
Fact Checker Tool — Systematically verifies specific claims against web sources.
Inspired by accountability tooling used in production AI systems.
"""
from __future__ import annotations
from typing import Type
from pydantic import BaseModel, Field

try:
    from crewai.tools import BaseTool
except ImportError:
    from langchain.tools import BaseTool


class FactCheckInput(BaseModel):
    claim: str = Field(..., description="The specific claim to verify")
    context: str = Field(default="", description="Additional context to help verify the claim")


class FactCheckerTool(BaseTool):
    """
    Verifies specific factual claims by searching for corroborating
    and contradicting evidence across multiple sources.

    This tool was inspired by accountability tracking systems used in 
    production multi-agent environments where agents need to hold each 
    other to high accuracy standards.
    """
    name: str = "fact_checker"
    description: str = (
        "Verify the accuracy of a specific factual claim by searching for "
        "corroborating and contradicting evidence. Use this when you need to "
        "check if a specific statement is true, false, or unverifiable. "
        "Input: a specific claim (and optional context). "
        "Returns: verification result with supporting/contradicting sources."
    )
    args_schema: Type[BaseModel] = FactCheckInput

    def _run(self, claim: str, context: str = "") -> str:
        """Verify a claim by searching for corroborating and contradicting evidence."""
        try:
            from duckduckgo_search import DDGS
            
            results_for = []
            results_against = []

            with DDGS() as ddgs:
                # Search for supporting evidence
                support_query = f'"{claim[:80]}" evidence fact'
                results_for = list(ddgs.text(support_query, max_results=3))
                
                # Search for contradicting evidence
                contradict_query = f'"{claim[:80]}" false debunked myth'
                results_against = list(ddgs.text(contradict_query, max_results=3))

            lines = [
                f"## Fact Check: {claim[:100]}{'...' if len(claim) > 100 else ''}",
                "",
                "### Supporting Evidence:",
            ]
            
            if results_for:
                for r in results_for:
                    lines.append(f"- **{r.get('title', 'Source')}** ({r.get('href', 'URL')})")
                    snippet = r.get("body", "")[:200]
                    if snippet:
                        lines.append(f"  > {snippet}")
            else:
                lines.append("- No strong supporting sources found")

            lines.extend(["", "### Contradicting/Qualifying Evidence:"])
            
            if results_against:
                for r in results_against:
                    lines.append(f"- **{r.get('title', 'Source')}** ({r.get('href', 'URL')})")
                    snippet = r.get("body", "")[:200]
                    if snippet:
                        lines.append(f"  > {snippet}")
            else:
                lines.append("- No strong contradicting evidence found")

            lines.extend([
                "",
                "### Preliminary Assessment:",
                f"Support sources: {len(results_for)} | Contradicting sources: {len(results_against)}",
                "Note: Final verification verdict should be determined by the verifier agent based on source quality and consensus.",
            ])

            return "\n".join(lines)

        except Exception as e:
            return (
                f"## Fact Check: {claim[:100]}\n\n"
                f"⚠️ Search unavailable ({e}). "
                f"Verification must rely on contextual reasoning and known facts."
            )
