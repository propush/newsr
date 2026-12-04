from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from threading import Event, Lock
from time import sleep

from newsr.domain import ViewMode
from newsr.tts.runner import PlannedItem, PlaybackRunner
from newsr.tts.script import SpeechSegment

from tests.tts.fakes import FakeAudioOutput, FakeTTSEngine


def planned(article_id: str, *texts: str) -> PlannedItem:
    return PlannedItem(
        article_id=article_id,
        scope_id="[ALL]",
        mode=ViewMode.FULL,
        segments=tuple(SpeechSegment(text, "en") for text in texts),
    )


class FakeHost:
    def __init__(self, items: list[PlannedItem]) -> None:
        self.queue = list(items)
        self.events: list[tuple[str, object]] = []
        self.peeks: list[str] = []
        self._lock = Lock()

    def start_next_item(self, runner: PlaybackRunner) -> PlannedItem | None:
        with self._lock:
            item = self.queue[0] if self.queue else None
            self.events.append(("started", item.article_id if item else None))
            return item

    def peek_next_item(self, runner: PlaybackRunner, after_article_id: str) -> PlannedItem | None:
        with self._lock:
            self.peeks.append(after_article_id)
            ids = [item.article_id for item in self.queue]
            if after_article_id not in ids:
                return None
            index = ids.index(after_article_id) + 1
            return self.queue[index] if index < len(self.queue) else None

    def item_finished(self, runner: PlaybackRunner, article_id: str) -> None:
        with self._lock:
            self.queue = [item for item in self.queue if item.article_id != article_id]
            self.events.append(("finished", article_id))

    def enqueue(self, item: PlannedItem) -> None:
        with self._lock:
            self.queue.append(item)

    def buffering_changed(self, runner: PlaybackRunner, buffering: bool) -> None:
        self.events.append(("buffering", buffering))

    def playback_failed(self, runner: PlaybackRunner, article_id: str | None, message: str) -> None:
        self.events.append(("failed", (article_id, message)))

    def playback_finished(self, runner: PlaybackRunner) -> None:
        self.events.append(("done", None))


def direct_dispatch(callback: Callable[..., object], *args: object) -> object:
    return callback(*args)


def make_runner(host: FakeHost, engine: FakeTTSEngine, output: FakeAudioOutput) -> PlaybackRunner:
    return PlaybackRunner(host=host, engine_provider=lambda: engine, output=output, dispatch=direct_dispatch)


def wait_until(predicate: Callable[[], bool]) -> None:
    for _ in range(500):
        if predicate():
            return
        sleep(0.01)
    raise AssertionError("condition was not reached")


def test_runner_plays_items_in_order_and_reports_completion() -> None:
    host = FakeHost([planned("a", "A intro", "A body"), planned("b", "B intro")])
    engine = FakeTTSEngine()
    output = FakeAudioOutput()
    runner = make_runner(host, engine, output)

    runner.start()
    runner.join(5)

    assert output.played == ["A intro", "A body", "B intro"]
    assert [event for event in host.events if event[0] in {"finished", "done"}] == [
        ("finished", "a"),
        ("finished", "b"),
        ("done", None),
    ]
    assert host.queue == []


def test_runner_prefetches_three_segments_ahead_across_items() -> None:
    host = FakeHost(
        [planned("a", "A intro", "A title"), planned("b", "B intro", "B title", "B body 1", "B body 2")]
    )
    engine = FakeTTSEngine()
    output = FakeAudioOutput(auto_finish=False)
    runner = make_runner(host, engine, output)

    runner.start()
    wait_until(lambda: output.played == ["A intro"])
    wait_until(lambda: len(engine.calls) == 4)
    assert [text for text, _language in engine.calls] == ["A intro", "A title", "B intro", "B title"]

    output.release()
    wait_until(lambda: len(engine.calls) == 5)
    assert engine.calls[-1][0] == "B body 1"
    runner.stop()
    runner.join(5)


def test_runner_skip_and_restart_interrupt_the_current_item() -> None:
    host = FakeHost([planned("a", "A intro", "A body"), planned("b", "B intro")])
    engine = FakeTTSEngine()
    output = FakeAudioOutput(auto_finish=False)
    runner = make_runner(host, engine, output)

    runner.start()
    wait_until(lambda: output.played == ["A intro"])
    output.release()
    wait_until(lambda: output.played == ["A intro", "A body"])

    runner.restart_item()
    wait_until(lambda: output.played[-1:] == ["A intro"] and len(output.played) == 3)
    assert ("finished", "a") not in host.events

    runner.skip()
    wait_until(lambda: output.played[-1:] == ["B intro"])
    assert ("finished", "a") in host.events
    runner.stop()
    runner.join(5)
    assert ("finished", "b") not in host.events


def test_runner_reports_synthesis_errors_and_stops() -> None:
    host = FakeHost([planned("a", "A intro", "broken body"), planned("b", "B intro")])
    engine = FakeTTSEngine(fail_on="broken")
    output = FakeAudioOutput()
    runner = make_runner(host, engine, output)

    runner.start()
    runner.join(5)

    assert output.played == ["A intro"]
    assert ("failed", ("a", "cannot speak broken")) in host.events
    assert ("finished", "a") not in host.events
    assert runner.is_cancelled


def test_runner_stop_cancels_blocked_playback() -> None:
    host = FakeHost([planned("a", "A intro")])
    output = FakeAudioOutput(auto_finish=False)
    runner = make_runner(host, FakeTTSEngine(), output)

    runner.start()
    wait_until(lambda: output.played == ["A intro"])
    runner.stop()
    runner.join(5)

    assert ("finished", "a") not in host.events
    assert ("done", None) not in host.events


def test_runner_reports_engine_construction_errors() -> None:
    host = FakeHost([planned("a", "A intro")])

    def broken_engine() -> FakeTTSEngine:
        raise RuntimeError("engine unavailable")

    runner = PlaybackRunner(
        host=host,
        engine_provider=broken_engine,
        output=FakeAudioOutput(),
        dispatch=direct_dispatch,
    )
    runner.start()
    runner.join(5)

    assert host.events == [("failed", (None, "engine unavailable"))]


def test_runner_seek_forward_moves_to_the_next_segment_and_past_the_end_finishes_the_item() -> None:
    host = FakeHost([planned("a", "A intro", "A title", "A body"), planned("b", "B intro")])
    engine = FakeTTSEngine()
    output = FakeAudioOutput(auto_finish=False)
    runner = make_runner(host, engine, output)

    runner.start()
    wait_until(lambda: output.played == ["A intro"])
    assert runner.current_segment_index == 0

    runner.seek_segment(1)
    wait_until(lambda: output.played == ["A intro", "A title"])
    assert runner.current_segment_index == 1

    runner.seek_segment(1)
    runner.seek_segment(1)
    wait_until(lambda: output.played[-1:] == ["B intro"])
    assert output.played == ["A intro", "A title", "B intro"]
    assert ("finished", "a") in host.events
    runner.stop()
    runner.join(5)


def test_runner_seek_back_restarts_a_long_played_segment_and_otherwise_goes_to_the_previous_one() -> None:
    host = FakeHost([planned("a", "A intro", "A title", "A body")])
    engine = FakeTTSEngine()
    output = FakeAudioOutput(auto_finish=False)
    runner = make_runner(host, engine, output)

    runner.start()
    wait_until(lambda: output.played == ["A intro"])
    output.release(2)
    wait_until(lambda: output.played == ["A intro", "A title", "A body"])

    output.elapsed = 10.0
    runner.seek_segment(-1)
    wait_until(lambda: len(output.played) == 4)
    assert output.played[-1] == "A body"

    output.elapsed = 1.0
    runner.seek_segment(-1)
    wait_until(lambda: len(output.played) == 5)
    assert output.played[-1] == "A title"

    runner.seek_segment(-1)
    runner.seek_segment(-1)
    wait_until(lambda: len(output.played) == 6)
    assert output.played[-1] == "A intro"
    assert [text for text, _language in engine.calls] == ["A intro", "A title", "A body"]
    assert ("finished", "a") not in host.events
    runner.stop()
    runner.join(5)


def test_runner_ignores_seek_between_items() -> None:
    host = FakeHost([planned("a", "A intro")])
    output = FakeAudioOutput(auto_finish=False)
    runner = make_runner(host, FakeTTSEngine(), output)

    assert runner.current_segment_index is None
    runner.seek_segment(1)
    runner.start()
    wait_until(lambda: output.played == ["A intro"])
    output.release()
    runner.join(5)

    assert output.played == ["A intro"]
    assert ("done", None) in host.events


def test_runner_waits_for_preparation_before_speaking_an_item() -> None:
    prepared = Event()
    host = FakeHost([replace(planned("a", "A intro", "A body"), prepared=prepared)])
    engine = FakeTTSEngine()
    output = FakeAudioOutput()
    runner = make_runner(host, engine, output)

    runner.start()
    wait_until(lambda: ("buffering", True) in host.events)
    assert engine.calls == []

    prepared.set()
    runner.join(5)
    assert output.played == ["A intro", "A body"]
    assert host.events.index(("buffering", False)) < host.events.index(("finished", "a"))


def test_runner_skip_and_stop_end_the_wait_for_preparation() -> None:
    host = FakeHost([replace(planned("a", "A intro"), prepared=Event()), planned("b", "B intro")])
    engine = FakeTTSEngine()
    output = FakeAudioOutput(auto_finish=False)
    runner = make_runner(host, engine, output)

    runner.start()
    wait_until(lambda: ("buffering", True) in host.events)
    runner.skip()
    wait_until(lambda: output.played == ["B intro"])
    assert ("finished", "a") in host.events
    assert [text for text, _language in engine.calls] == ["B intro"]
    runner.stop()
    runner.join(5)

    waiting = FakeHost([replace(planned("c", "C intro"), prepared=Event())])
    stopped = make_runner(waiting, engine, FakeAudioOutput())
    stopped.start()
    wait_until(lambda: ("buffering", True) in waiting.events)
    stopped.stop()
    stopped.join(5)
    assert ("finished", "c") not in waiting.events
    assert ("done", None) not in waiting.events


def test_runner_does_not_prefetch_an_unprepared_next_item() -> None:
    prepared = Event()
    host = FakeHost([planned("a", "A intro"), replace(planned("b", "B intro", "B body"), prepared=prepared)])
    engine = FakeTTSEngine()
    output = FakeAudioOutput(auto_finish=False)
    runner = make_runner(host, engine, output)

    runner.start()
    wait_until(lambda: output.played == ["A intro"])
    assert [text for text, _language in engine.calls] == ["A intro"]

    prepared.set()
    output.release()
    wait_until(lambda: output.played == ["A intro", "B intro"])
    runner.stop()
    runner.join(5)


def test_runner_asks_for_the_following_item_once_per_item() -> None:
    host = FakeHost([planned("a", "A1", "A2", "A3", "A4", "A5"), planned("b", "B1", "B2")])
    engine = FakeTTSEngine()
    output = FakeAudioOutput()
    runner = make_runner(host, engine, output)

    runner.start()
    runner.join(5)

    assert output.played == ["A1", "A2", "A3", "A4", "A5", "B1", "B2"]
    assert host.peeks == ["a", "b"]


def test_runner_asks_for_the_following_item_again_after_the_queue_changes() -> None:
    host = FakeHost([planned("a", "A1", "A2", "A3")])
    engine = FakeTTSEngine()
    output = FakeAudioOutput(auto_finish=False)
    runner = make_runner(host, engine, output)

    runner.start()
    wait_until(lambda: output.played == ["A1"])
    assert host.peeks == ["a"]

    host.enqueue(planned("b", "B1"))
    runner.invalidate_upcoming()
    output.release()
    wait_until(lambda: output.played == ["A1", "A2"])
    assert host.peeks == ["a", "a"]
    assert ("B1", "en") in engine.calls

    output.release()
    wait_until(lambda: output.played == ["A1", "A2", "A3"])
    assert host.peeks == ["a", "a"]
    runner.stop()
    runner.join(5)


def test_runner_posts_buffering_changes_without_waiting_for_the_host() -> None:
    prepared = Event()
    host = FakeHost([replace(planned("a", "A intro"), prepared=prepared)])
    posted: list[tuple[str, tuple[object, ...]]] = []

    def post(callback: Callable[..., object], *args: object) -> None:
        posted.append((callback.__name__, args[1:]))

    runner = PlaybackRunner(
        host=host,
        engine_provider=FakeTTSEngine,
        output=FakeAudioOutput(),
        dispatch=direct_dispatch,
        post=post,
    )
    runner.start()
    wait_until(lambda: posted == [("buffering_changed", (True,))])
    prepared.set()
    runner.join(5)

    assert posted == [("buffering_changed", (True,)), ("buffering_changed", (False,))]
    assert [event for event in host.events if event[0] == "buffering"] == []
    assert ("finished", "a") in host.events
