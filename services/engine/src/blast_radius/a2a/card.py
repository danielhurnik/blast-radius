"""What other agents read first, at ``/.well-known/agent-card.json``."""

from __future__ import annotations

from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill
from a2a.utils.constants import PROTOCOL_VERSION_1_0, TransportProtocol

from blast_radius import __version__

RPC_PATH = "/a2a/jsonrpc"


def agent_card(address: str) -> AgentCard:
    return AgentCard(
        name="Blast Radius",
        description="Tells what a change to a git repository on this computer would touch, with sources.",
        version=__version__,
        supported_interfaces=[
            AgentInterface(
                protocol_binding=TransportProtocol.JSONRPC,
                protocol_version=PROTOCOL_VERSION_1_0,
                url=f"{address}{RPC_PATH}",
            )
        ],
        capabilities=AgentCapabilities(streaming=True, push_notifications=False),
        default_input_modes=["text/plain", "application/json"],
        default_output_modes=["application/json", "text/markdown"],
        skills=[
            AgentSkill(
                id="impact-brief",
                name="Impact brief for a ticket",
                description="Send the ticket as text. When several repositories are indexed, add a data part "
                '{"repository": "<name>"}. The task becomes "input required" when the brief is ready. Then a person '
                "has to approve it on the page that the status names; an agent cannot. Subscribe to the task to "
                "receive the brief, as JSON and as Markdown, once it has been approved.",
                tags=["code", "impact-analysis", "planning"],
                examples=["Payouts in dollars are sometimes a cent short of what the statement says."],
            )
        ],
    )
