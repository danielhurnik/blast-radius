"""The steps of the agent.

Each one takes the state, does its work, writes into the event log what happened, and returns what has changed. They can
search, read the code graph and ask a model. There is nothing here with which they could change a file or run a command.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Awaitable, Callable, Iterator, Sequence
from itertools import groupby
from typing import Literal

from langgraph.types import Command, interrupt

from blast_radius.agent.answers import analyse, write_plan
from blast_radius.agent.brief import compose, count
from blast_radius.agent.calls import Calls
from blast_radius.agent.critic import Case, plant_fault, review
from blast_radius.agent.facts import origin_of, reaching_tests
from blast_radius.agent.journal import Journal, Step
from blast_radius.agent.llm import ChatModel
from blast_radius.agent.prompts import MAX_TICKET, PROMPT_VERSION, PlanRequest
from blast_radius.agent.state import AgentState, Outcome, Usage, dump, load
from blast_radius.graph.store import GraphReader
from blast_radius.models.domain import (
    CriticReport,
    Decision,
    Evidence,
    ImpactItem,
    Plan,
    Provenance,
    RankedFile,
)
from blast_radius.models.events import (
    AnalysisReady,
    CriticReported,
    EntryPointsFound,
    PlanReady,
    RetrievalReady,
    RingFound,
)
from blast_radius.retrieval.service import Retriever
from blast_radius.settings import Settings
from blast_radius.storage.runs import RecordedDecision
from blast_radius.tracing import span

MAX_REVISIONS = 3
"""The first brief and two more. Whoever sends back the third one ends the run."""


def outcome_of(decision: Decision, revision: int) -> Outcome | None:
    """How a decision ends the run. None if the agent goes on with another revision."""
    if decision == "approve":
        return "approved"
    return "closed" if revision >= MAX_REVISIONS else None


class Nodes:
    def __init__(
        self,
        *,
        journal: Journal,
        graph: GraphReader,
        retriever: Callable[[], Awaitable[Retriever]],
        chat: ChatModel,
        settings: Settings,
    ) -> None:
        self._journal = journal
        self._graph = graph
        self._retriever = retriever
        self._chat = chat
        self._settings = settings

    async def retrieve(self, state: AgentState) -> AgentState:
        async with self._journal.step("retrieve", state) as step:
            origin = await origin_of(self._graph, state["snapshot"])
            retriever = await self._retriever()
            found = await retriever.retrieve(state["snapshot"], state["ticket"], state["channels"])
            entries = [file for file in found.ranked if file.relation == "entry"]
            await step.send(EntryPointsFound, files=entries, terms=found.terms)
            for ring in _rings(found.ranked):
                await step.send(RingFound, relation=ring[0].relation, hops=ring[0].hops, files=ring)
            await step.send(
                RetrievalReady,
                corpus_files=found.corpus_files,
                evidence=found.evidence,
                tests=found.tests,
                queries=found.queries,
                config_hash=found.config_hash,
                ms=found.ms,
            )
            files = len({item.file for item in found.evidence})
            step.summary = f"{count(len(found.evidence), 'piece')} of code in {count(files, 'file')}"
        return AgentState(
            commit=origin.commit,
            embedding_model=origin.embedding_model,
            embedding_digest=origin.embedding_digest,
            retrieval_config=found.config_hash,
            evidence=dump(found.evidence),
        )

    async def analyse(self, state: AgentState) -> AgentState:
        async with self._journal.step("analyse", state) as step:
            calls = self._calls(step, state)
            evidence = load(Evidence, state["evidence"])
            result = await analyse(calls.ask, state["ticket"], evidence, num_ctx=self._settings.num_ctx)
            await step.send(AnalysisReady, revision=state["revision"], impacts=result.impacts)
            roles = Counter(impact.role for impact in result.impacts)
            step.summary = (
                f"{roles['edit']} likely to change, {roles['check']} to check, {roles['unaffected']} not affected"
            )
            step.summary += _left_out(evidence, result.evidence)
            if len(state["ticket"]) > MAX_TICKET:
                step.summary += f". Only the first {MAX_TICKET:,} characters of the ticket were read"
        return AgentState(evidence=dump(result.evidence), impacts=dump(result.impacts), usage=calls.usage.model_dump())

    async def plan(self, state: AgentState) -> AgentState:
        async with self._journal.step("plan", state) as step:
            calls = self._calls(step, state)
            evidence = load(Evidence, state["evidence"])
            request = PlanRequest(
                impacts=load(ImpactItem, state["impacts"]),
                feedback=state["feedback"],
                previous=Plan.model_validate(state["plan"]) if "plan" in state else None,
                findings=CriticReport.model_validate(state["report"]).findings if "report" in state else (),
            )
            draft = await write_plan(calls.ask, state["ticket"], evidence, request)
            plan = draft.plan
            step.summary = count(len(plan.steps), "step") + _left_out(evidence, draft.evidence)
            if state["inject_fault"] and (state["revision"], state["attempt"]) == (1, 1):
                plan = plant_fault(plan)
                step.summary += ", and one planted to test the check"
            await step.send(PlanReady, revision=state["revision"], attempt=state["attempt"], plan=plan)
        return AgentState(plan=plan.model_dump(mode="json"), usage=calls.usage.model_dump())

    async def critic(self, state: AgentState) -> Command[Literal["plan", "signoff"]]:
        async with self._journal.step("critic", state) as step:
            await origin_of(self._graph, state["snapshot"])
            plan = Plan.model_validate(state["plan"])
            impacts = load(ImpactItem, state["impacts"])
            case = Case(state["ticket"], state["feedback"], load(Evidence, state["evidence"]), impacts)
            result = await review(
                self._graph,
                state["snapshot"],
                case,
                plan,
                revision=state["revision"],
                attempt=state["attempt"],
                previous=CriticReport.model_validate(state["report"]) if state["attempt"] > 1 else None,
            )
            await step.send(CriticReported, report=result.report)
            step.summary = _verdict(result.report)
            report = result.report.model_dump(mode="json")
            if result.report.action == "revise":
                return Command(goto="plan", update=AgentState(report=report, attempt=state["attempt"] + 1))
            brief = compose(
                run_id=state["run_id"],
                title=state["title"],
                ticket=state["ticket"],
                impacts=impacts,
                plan=plan,
                review=result,
                tests=await reaching_tests(self._graph, state["snapshot"], case.edited),
                provenance=self._provenance(state),
            )
            return Command(goto="signoff", update=AgentState(report=report, brief=brief.model_dump(mode="json")))

    async def signoff(self, state: AgentState) -> Command[Literal["plan", "finalize"]]:
        """Runs twice. The first time ``interrupt`` ends it, the second time it returns the decision.

        The events of this step come from the runner: it is the one who knows when the question was asked and answered.
        """
        with span("signoff", "step", revision=state["revision"]):
            answer = interrupt({"brief_sha256": state["brief"]["sha256"], "revision": state["revision"]})
        given = RecordedDecision.model_validate(answer)
        outcome = outcome_of(given.decision, state["revision"])
        if outcome is not None:
            return Command(goto="finalize", update=AgentState(outcome=outcome, attempt=1))
        feedback = [*state["feedback"], given.feedback]
        return Command(goto="plan", update=AgentState(revision=state["revision"] + 1, attempt=1, feedback=feedback))

    async def finalize(self, state: AgentState) -> None:
        async with self._journal.step("finalize", state) as step:
            step.summary = {
                "approved": "The brief is approved",
                "closed": f"Sent back {MAX_REVISIONS} times, so there is no approved brief",
            }[state["outcome"]]

    def _calls(self, step: Step, state: AgentState) -> Calls:
        return Calls(self._chat, step, Usage.model_validate(state["usage"]))

    def _provenance(self, state: AgentState) -> Provenance:
        usage = Usage.model_validate(state["usage"])
        return Provenance(
            provider=self._chat.provider,
            model=self._chat.name,
            model_digest=usage.model_digest,
            embedding_model=state["embedding_model"],
            embedding_digest=state["embedding_digest"],
            seed=self._settings.seed,
            prompt_version=PROMPT_VERSION,
            retrieval_config=state["retrieval_config"],
            snapshot=state["snapshot"],
            commit=state["commit"],
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            tokens_per_second=usage.tokens_per_second,
            ms=usage.ms,
        )


def _rings(files: Sequence[RankedFile]) -> Iterator[list[RankedFile]]:
    """What the walk through the graph has reached, from the inside out. What uses an entry point comes before what it
    uses."""

    def place(file: RankedFile) -> tuple[int, bool]:
        return file.hops, file.relation != "dependent"

    reached = sorted((file for file in files if file.relation != "entry"), key=place)
    for _, ring in groupby(reached, key=place):
        yield list(ring)


def _left_out(evidence: Sequence[Evidence], shown: Sequence[Evidence]) -> str:
    missing = len(evidence) - len(shown)
    return f". {count(missing, 'piece')} did not fit" if missing else ""


def _verdict(report: CriticReport) -> str:
    if report.passed:
        return f"{report.names_verified} of {report.names_checked} names exist"
    problems = count(sum(finding.severity == "blocking" for finding in report.findings), "problem")
    return f"{problems}, sent back" if report.action == "revise" else f"{problems} left, for the reviewer to judge"
