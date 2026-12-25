"""The client for Ollama, against a small server that answers the way Ollama does."""

from __future__ import annotations

import asyncio
import json
import math
import threading
from collections.abc import AsyncIterator, Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar

import pytest

from blast_radius.errors import Unavailable
from blast_radius.ollama import ChatStream, ContextOverflow, OllamaClient
from tests.serving import free_port

QUESTION = [{"role": "user", "content": "How many files?"}]


class FakeOllama(BaseHTTPRequestHandler):
    """``answers`` holds one function per address. It gets the handler and the body of the request."""

    protocol_version = "HTTP/1.1"
    answers: ClassVar[dict[str, Callable[[FakeOllama, Any], None]]] = {}
    bodies: ClassVar[list[dict[str, Any]]] = []
    was_left = threading.Event()

    def do_GET(self) -> None:
        self.answers[self.path](self, None)

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        self.bodies.append(body)
        self.answers[self.path](self, body)

    def reply(self, content: Any, status: int = 200) -> None:
        data = json.dumps(content).encode()
        self.send_response(status)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def begin(self) -> None:
        self.send_response(200)
        self.send_header("transfer-encoding", "chunked")
        self.end_headers()

    def line(self, content: Any) -> None:
        data = json.dumps(content).encode() + b"\n"
        self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))

    def end(self) -> None:
        self.wfile.write(b"0\r\n\r\n")

    def log_message(self, *_: object) -> None:
        pass


@pytest.fixture
def server() -> Iterator[ThreadingHTTPServer]:
    FakeOllama.answers = {}
    FakeOllama.bodies = []
    FakeOllama.was_left.clear()
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
async def client(server: ThreadingHTTPServer) -> AsyncIterator[OllamaClient]:
    async with OllamaClient(f"http://127.0.0.1:{server.server_port}") as client:
        yield client


def ask(
    client: OllamaClient,
    question: list[dict[str, str]] = QUESTION,
    *,
    max_tokens: int = 50,
    choices: tuple[str, ...] = (),
) -> ChatStream:
    return client.chat(
        "gemma3:4b",
        question,
        schema={"type": "object"},
        num_ctx=8192,
        max_tokens=max_tokens,
        seed=7,
        choices=choices,
    )


def piece(text: str, **alternatives: float) -> dict[str, Any]:
    """One token of an answer, and how likely others were in its place."""
    line: dict[str, Any] = {"message": {"role": "assistant", "content": text}, "done": False}
    if alternatives:
        others = [{"token": token, "logprob": math.log(share)} for token, share in alternatives.items()]
        line["logprobs"] = [{"token": text, "logprob": -0.1, "top_logprobs": others}]
    return line


DONE = {
    "message": {"role": "assistant", "content": ""},
    "done": True,
    "done_reason": "stop",
    "prompt_eval_count": 900,
    "eval_count": 30,
    "load_duration": 2_000_000,
    "eval_duration": 1_500_000_000,
}


def answers_with(*lines: Any) -> Callable[[FakeOllama, Any], None]:
    def answer(handler: FakeOllama, _: Any) -> None:
        handler.begin()
        for line in lines:
            handler.line(line)
        handler.end()

    return answer


async def test_an_answer_arrives_in_pieces_and_then_brings_its_numbers(client: OllamaClient) -> None:
    FakeOllama.answers["/api/chat"] = answers_with(piece('{"files":'), piece(" 3}"), DONE)
    stream = ask(client)
    assert [text async for text in stream] == ['{"files":', " 3}"]
    stats = stream.stats
    assert (stats.input_tokens, stats.output_tokens, stats.finish_reason) == (900, 30, "stop")
    assert (stats.load_ms, stats.tokens_per_second) == (2.0, 20.0)


async def test_nothing_is_shortened_and_the_model_is_never_loaded_twice(client: OllamaClient) -> None:
    FakeOllama.answers["/api/chat"] = answers_with(DONE)
    async for _ in ask(client):
        pass
    async for _ in ask(client, [{"role": "user", "content": "And now something longer."}], max_tokens=900):
        pass
    first, second = FakeOllama.bodies
    assert first["truncate"] is second["truncate"] is False
    # Ollama loads the model again when any of the options differs that is not about a single answer.
    about_the_answer = {"num_predict", "temperature", "seed"}
    kept = [{k: v for k, v in body["options"].items() if k not in about_the_answer} for body in (first, second)]
    assert kept[0] == kept[1]
    assert set(kept[0]) == {"num_ctx", "num_batch"}


async def likelihood(client: OllamaClient, *pieces: dict[str, Any]) -> dict[str, float]:
    """In percent, for the choices yes and no."""
    FakeOllama.answers["/api/chat"] = answers_with(*pieces, DONE)
    stream = ask(client, choices=("yes", "no"))
    async for _ in stream:
        pass
    return {choice: round(100 * math.exp(value), 1) for choice, value in stream.stats.likelihood.items()}


async def test_how_likely_each_choice_was(client: OllamaClient) -> None:
    assert await likelihood(client, piece('"'), piece("yes", yes=0.7, no=0.2, maybe=0.1)) == {"yes": 70.0, "no": 20.0}
    assert FakeOllama.bodies[0]["logprobs"] is True
    assert FakeOllama.bodies[0]["top_logprobs"] >= 5


async def test_spellings_of_the_same_choice_are_added_up(client: OllamaClient) -> None:
    spellings = {"yes": 0.5, " Yes": 0.1, '"yes"': 0.1, "no": 0.1, "NO": 0.05}
    assert await likelihood(client, piece("Yes", **spellings)) == {"yes": 70.0, "no": 15.0}


async def test_a_choice_that_was_not_reported_was_at_most_as_likely_as_the_rest(client: OllamaClient) -> None:
    assert await likelihood(client, piece("yes", yes=0.9, sure=0.02, right=0.01)) == {"yes": 90.0, "no": 1.0}


async def test_the_last_choice_in_an_answer_is_the_one_that_counts(client: OllamaClient) -> None:
    reason = piece(" no", no=0.9, yes=0.1)  # as in "there is no test for it"
    assert await likelihood(client, reason, piece("yes", yes=0.8, no=0.2), piece('"}', no=0.3)) == {
        "yes": 80.0,
        "no": 20.0,
    }


async def test_without_choices_nobody_asks_how_likely_they_were(client: OllamaClient) -> None:
    FakeOllama.answers["/api/chat"] = answers_with(piece("yes", yes=0.8, no=0.2), DONE)
    stream = ask(client)
    async for _ in stream:
        pass
    assert "logprobs" not in FakeOllama.bodies[0]
    assert stream.stats.likelihood == {}


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("the input length exceeds the context length", ContextOverflow),
        ("request (9000 tokens) exceeds the available context size (8192 tokens)", ContextOverflow),
        ("model runner has unexpectedly stopped", Unavailable),
    ],
)
async def test_a_prompt_that_is_too_long_is_told_apart_from_other_errors(
    client: OllamaClient, message: str, expected: type[Exception]
) -> None:
    FakeOllama.answers["/api/chat"] = lambda handler, _: handler.reply({"error": message}, 400)
    with pytest.raises(expected, match=message.split("(")[0].strip()):
        async for _ in ask(client):
            pass


async def test_an_error_in_the_middle_of_an_answer_is_not_the_end_of_the_answer(client: OllamaClient) -> None:
    FakeOllama.answers["/api/chat"] = answers_with(piece('{"files":'), {"error": "out of memory"})
    with pytest.raises(Unavailable, match="out of memory"):
        async for _ in ask(client):
            pass


async def test_a_server_that_dies_while_it_answers(client: OllamaClient) -> None:
    def die(handler: FakeOllama, _: Any) -> None:
        handler.begin()
        handler.line(piece('{"files":'))
        handler.close_connection = True

    FakeOllama.answers["/api/chat"] = die
    with pytest.raises(Unavailable, match="Lost the connection"):
        async for _ in ask(client):
            pass


async def test_a_cancelled_question_closes_the_connection_so_that_the_model_stops(client: OllamaClient) -> None:
    has_begun = threading.Event()

    def talk(handler: FakeOllama, _: Any) -> None:
        handler.begin()
        try:
            while True:
                handler.line(piece("and "))
                has_begun.set()
        except OSError:
            handler.was_left.set()
            handler.close_connection = True

    FakeOllama.answers["/api/chat"] = talk

    async def listen() -> None:
        async for _ in ask(client):
            pass

    listening = asyncio.create_task(listen())
    assert await asyncio.to_thread(has_begun.wait, 5)
    listening.cancel()
    with pytest.raises(asyncio.CancelledError):
        await listening
    assert await asyncio.to_thread(FakeOllama.was_left.wait, 5)


async def test_a_model_is_named_with_the_digest_of_what_is_installed(client: OllamaClient) -> None:
    installed = {
        "models": [{"name": "nomic-embed-text:latest", "digest": "0a10"}, {"name": "gemma3:4b", "digest": "a2af"}]
    }
    FakeOllama.answers["/api/tags"] = lambda handler, _: handler.reply(installed)
    assert (await client.model("nomic-embed-text")).digest == "0a10"
    assert (await client.model("gemma3:4b")).digest == "a2af"
    with pytest.raises(Unavailable, match="Run `ollama pull gemma3:12b` once"):
        await client.model("gemma3:12b")


@pytest.mark.parametrize("name", ["gemma3:cloud", "gpt-oss:120b-cloud", "Kimi-K2:Cloud", "some-model-cloud"])
async def test_a_model_that_ollama_would_send_away_is_refused_by_its_name(client: OllamaClient, name: str) -> None:
    with pytest.raises(Unavailable, match="only uses models on this machine"):
        await client.model(name)
    assert FakeOllama.bodies == []


async def test_a_harmless_name_does_not_hide_a_model_that_runs_elsewhere(client: OllamaClient) -> None:
    stub = {"name": "helper:latest", "digest": "ff", "remote_host": "https://ollama.com:443", "remote_model": "big"}
    FakeOllama.answers["/api/tags"] = lambda handler, _: handler.reply({"models": [stub]})
    with pytest.raises(Unavailable, match=r"forwards to https://ollama\.com"):
        await client.model("helper")


async def test_where_the_model_runs(client: OllamaClient) -> None:
    loaded = {"name": "gemma3:4b", "digest": "a2af", "size": 4000, "size_vram": 3000, "context_length": 8192}
    FakeOllama.answers["/api/ps"] = lambda handler, _: handler.reply({"models": [loaded]})
    placement = await client.placement("gemma3:4b")
    assert placement is not None
    assert (placement.digest, placement.gpu_percent, placement.context) == ("a2af", 75, 8192)
    assert await client.placement("llama3") is None


async def test_every_text_gets_a_vector(client: OllamaClient) -> None:
    FakeOllama.answers["/api/embed"] = lambda handler, _: handler.reply({"embeddings": [[1.0, 0.0]]})
    assert await client.embed("nomic-embed-text", ["one"]) == [[1.0, 0.0]]
    assert FakeOllama.bodies[0]["truncate"] is False
    with pytest.raises(Unavailable, match="1 vectors for 2 texts"):
        await client.embed("nomic-embed-text", ["one", "two"])


async def test_without_a_server_there_is_no_version_and_a_clear_message() -> None:
    async with OllamaClient(f"http://127.0.0.1:{free_port()}") as client:
        assert await client.version() is None
        with pytest.raises(Unavailable, match="Ollama is not running"):
            await client.model("gemma3:4b")
