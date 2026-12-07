"""The interview's background apps (C8-27, owner 2026-12-06): the start inventory, the apps
opened and closed, the blocked ones and the switches to them, folded into one row per run."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from hirevion_core.proctoring.applications import fold

T0 = datetime(2026, 12, 6, 10, 0, tzinfo=UTC)
END = T0 + timedelta(minutes=30)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def event(seq: int, kind: str, seconds: float, **details: Any) -> SimpleNamespace:
    duration = details.pop("duration_ms", None)
    return SimpleNamespace(
        seq=seq, event=kind, started_at=at(seconds), duration_ms=duration, details=details
    )


def opened(seq: int, seconds: float, pid: int, name: str, **extra: Any) -> SimpleNamespace:
    return event(
        seq,
        "APPLICATION_OPENED",
        seconds,
        pid=pid,
        name=name,
        publisher=extra.pop("publisher", None),
        already_running=extra.pop("already_running", False),
        **extra,
    )


def closed(seq: int, seconds: float, pid: int, name: str, **extra: Any) -> SimpleNamespace:
    return event(seq, "APPLICATION_CLOSED", seconds, pid=pid, name=name, **extra)


def rows(events: list[SimpleNamespace], inventory: list[dict[str, Any]] | None = None) -> list:
    return fold(events, inventory, monitored_from=T0, monitored_to=END)


def test_an_interview_with_no_apps_has_no_rows() -> None:
    assert rows([]) == []
    assert rows([], [{"name": "svchost.exe", "window_titles": []}]) == []


def test_an_app_opened_and_closed_has_both_times_and_how_long() -> None:
    (run,) = rows([opened(1, 60, 40, "notepad.exe"), closed(2, 150, 40, "notepad.exe")])
    assert run.name == "notepad.exe" and run.publisher is None
    assert run.opened_at == at(60) and run.closed_at == at(150)
    assert run.open_ms == 90_000 and not run.still_open
    assert not run.already_running and not run.blocked


def test_an_app_still_open_at_the_end_counts_until_the_end() -> None:
    (run,) = rows([opened(1, 60, 40, "notepad.exe", publisher="Notepad Corp")])
    assert run.closed_at is None and run.still_open
    assert run.open_ms == int((END - at(60)).total_seconds() * 1000)
    assert run.publisher == "Notepad Corp"


def test_opening_an_app_again_is_a_second_run() -> None:
    found = rows(
        [
            opened(1, 10, 40, "notepad.exe"),
            closed(2, 20, 40, "notepad.exe"),
            opened(3, 30, 41, "notepad.exe"),
            closed(4, 45, 41, "notepad.exe"),
        ]
    )
    assert [(r.opened_at, r.closed_at) for r in found] == [(at(10), at(20)), (at(30), at(45))]


def test_apps_open_at_the_start_come_from_the_inventory_and_can_close() -> None:
    inventory = [
        {"name": "excel.exe", "publisher": "Microsoft Corporation", "window_titles": ["Book1"]},
        {"name": "svchost.exe", "window_titles": []},
    ]
    found = rows([closed(1, 300, 7, "excel.exe", already_running=True)], inventory)
    (excel,) = found
    assert excel.already_running and excel.opened_at is None
    assert excel.closed_at == at(300) and excel.open_ms == 300_000
    assert excel.publisher == "Microsoft Corporation"


def test_an_app_running_at_the_start_that_shows_a_window_opens_then() -> None:
    (slack,) = rows([opened(1, 90, 5, "slack.exe", already_running=True)])
    assert slack.already_running and slack.opened_at == at(90) and slack.still_open


def test_a_blocked_app_is_marked_with_its_category() -> None:
    found = rows(
        [
            opened(1, 60, 77, "chatgpt.exe"),
            event(
                2,
                "BLOCKED_PROCESS_DETECTED",
                60,
                pid=77,
                name="chatgpt.exe",
                window_titles=["ChatGPT"],
                server={"category": "ai_assistant"},
            ),
            closed(3, 120, 77, "chatgpt.exe"),
        ]
    )
    (run,) = found
    assert run.blocked and run.category == "ai_assistant"
    assert run.opened_at == at(60) and run.closed_at == at(120)


def test_a_blocked_process_without_a_window_is_listed_with_no_close_known() -> None:
    (run,) = rows(
        [event(1, "BLOCKED_PROCESS_DETECTED", 30, pid=9, name="anydesk.exe", window_titles=[])]
    )
    assert run.blocked and run.opened_at == at(30)
    assert run.closed_at is None and not run.still_open and run.open_ms is None


def test_switching_to_an_app_is_counted_with_the_time_away() -> None:
    found = rows(
        [
            opened(1, 60, 40, "notepad.exe"),
            event(2, "APPLICATION_FOCUS_CHANGE", 70, apps=["notepad.exe"], duration_ms=8_000),
            event(
                3,
                "APPLICATION_FOCUS_CHANGE",
                200,
                apps=["notepad.exe", "chrome.exe"],
                duration_ms=5_000,
            ),
        ],
        [{"name": "chrome.exe", "window_titles": ["New tab"]}],
    )
    by_name = {run.name: run for run in found}
    assert by_name["notepad.exe"].switches == 2 and by_name["notepad.exe"].away_ms == 13_000
    assert by_name["chrome.exe"].switches == 1 and by_name["chrome.exe"].away_ms == 5_000


def test_an_app_seen_only_in_a_switch_is_still_listed() -> None:
    (run,) = rows([event(1, "APPLICATION_FOCUS_CHANGE", 50, apps=["code.exe"], duration_ms=4_000)])
    assert run.name == "code.exe" and run.switches == 1
    assert run.opened_at is None and not run.already_running and not run.still_open


def test_rows_come_in_the_order_the_apps_were_first_seen() -> None:
    found = rows(
        [opened(1, 90, 40, "notepad.exe"), opened(2, 30, 41, "paint.exe")],
        [{"name": "excel.exe", "window_titles": ["Book1"]}],
    )
    assert [run.name for run in found] == ["excel.exe", "paint.exe", "notepad.exe"]


def test_an_app_with_many_processes_is_one_row() -> None:
    """Live data (C8-27): ChatGPT's processes were each reported as blocked at the start."""
    blocked = [
        event(
            seq,
            "BLOCKED_PROCESS_DETECTED",
            5,
            pid=pid,
            name="ChatGPT.exe",
            already_running=True,
            server={"category": "ai_assistant"},
        )
        for seq, pid in ((1, 900), (2, 901), (3, 902))
    ]
    (run,) = rows(blocked)
    assert run.blocked and run.already_running
    # Running before monitoring began: it didn't open at the moment it was detected.
    assert run.opened_at is None and run.category == "ai_assistant"


def test_an_app_with_two_windows_closes_with_the_last() -> None:
    (run,) = rows(
        [
            opened(1, 10, 40, "notepad.exe"),
            opened(2, 20, 41, "notepad.exe"),
            closed(3, 30, 40, "notepad.exe"),
            closed(4, 50, 41, "notepad.exe"),
        ]
    )
    assert run.opened_at == at(10) and run.closed_at == at(50) and run.open_ms == 40_000


def test_an_app_open_at_the_start_in_two_windows_closes_with_the_last() -> None:
    inventory = [
        {"name": "Code.exe", "window_titles": ["main.py"]},
        {"name": "Code.exe", "window_titles": ["notes.md"]},
    ]
    one = rows([closed(1, 60, 7, "Code.exe", already_running=True)], inventory)
    assert len(one) == 1 and one[0].closed_at is None and one[0].still_open
    both = rows(
        [
            closed(1, 60, 7, "Code.exe", already_running=True),
            closed(2, 90, 8, "Code.exe", already_running=True),
        ],
        inventory,
    )
    assert len(both) == 1 and both[0].closed_at == at(90) and not both[0].still_open


def test_a_blocked_app_at_the_start_that_shows_a_window_is_the_same_row() -> None:
    (run,) = rows(
        [
            event(
                1, "BLOCKED_PROCESS_DETECTED", 5, pid=900, name="ChatGPT.exe", already_running=True
            ),
            opened(2, 120, 905, "ChatGPT.exe", already_running=True),
            closed(3, 180, 905, "ChatGPT.exe", already_running=True),
        ]
    )
    assert run.blocked and run.opened_at == at(120) and run.closed_at == at(180)


# Background apps (C8-29, owner 2026-12-07: "record every background apps that are running
# during the interview"): processes without a window, outside the Windows directory.


def background(rows_: list) -> list:
    return [run for run in rows_ if run.background]


def test_background_apps_at_the_start_come_from_the_inventory_one_row_per_name() -> None:
    inventory = [
        {
            "name": "Docker Desktop.exe",
            "path": r"C:\Program Files\Docker\Docker Desktop.exe",
            "publisher": "Docker Inc",
            "window_titles": [],
        },
        {
            "name": "com.docker.backend.exe",
            "path": r"C:\Program Files\Docker\backend.exe",
            "window_titles": [],
        },
        {
            "name": "com.docker.backend.exe",
            "path": r"C:\Program Files\Docker\backend.exe",
            "window_titles": [],
        },
        # Windows' own processes, ones with no path and the interview's own are left out.
        {"name": "svchost.exe", "path": r"C:\WINDOWS\system32\svchost.exe", "window_titles": []},
        {"name": "Registry", "path": None, "window_titles": []},
        {
            "name": "msedgewebview2.exe",
            "path": r"C:\Program Files (x86)\Microsoft\Edge.exe",
            "window_titles": [],
            "interview_app": True,
        },
    ]
    found = rows([], inventory)
    assert [run.name for run in found] == ["Docker Desktop.exe", "com.docker.backend.exe"]
    docker = found[0]
    assert docker.background and docker.already_running and docker.opened_at is None
    assert docker.publisher == "Docker Inc"
    assert docker.still_open and docker.closed_at is None
    assert docker.open_ms == int((END - T0).total_seconds() * 1000)
    assert not docker.blocked and docker.switches == 0


def test_a_background_app_opened_and_closed_during_the_interview() -> None:
    found = rows(
        [
            opened(1, 60, 300, "OneDrive.exe", publisher="Microsoft Corporation", background=True),
            event(2, "APPLICATION_CLOSED", 200, name="OneDrive.exe", background=True),
        ]
    )
    (run,) = found
    assert run.background and not run.already_running
    assert run.opened_at == at(60) and run.closed_at == at(200) and run.open_ms == 140_000
    assert not run.still_open and run.publisher == "Microsoft Corporation"


def test_a_background_app_running_at_the_start_can_close() -> None:
    inventory = [{"name": "Docker Desktop.exe", "path": r"D:\Apps\Docker.exe", "window_titles": []}]
    closing = event(
        1,
        "APPLICATION_CLOSED",
        90,
        name="Docker Desktop.exe",
        already_running=True,
        background=True,
    )
    (run,) = rows([closing], inventory)
    assert run.background and run.already_running
    assert run.closed_at == at(90) and run.open_ms == 90_000 and not run.still_open


def test_a_background_app_started_again_is_a_second_run() -> None:
    found = rows(
        [
            opened(1, 10, 300, "helper.exe", background=True),
            event(2, "APPLICATION_CLOSED", 20, name="helper.exe", background=True),
            opened(3, 30, 301, "helper.exe", background=True),
        ]
    )
    assert [(r.opened_at, r.closed_at, r.still_open) for r in found] == [
        (at(10), at(20), False),
        (at(30), None, True),
    ]


def test_background_events_never_touch_the_windowed_rows() -> None:
    found = rows(
        [
            opened(1, 10, 40, "notepad.exe"),
            event(2, "APPLICATION_CLOSED", 20, name="notepad.exe", background=True),
        ]
    )
    (run,) = found
    assert not run.background and run.still_open and run.closed_at is None


def test_an_app_in_the_main_list_isnt_repeated_as_a_background_app() -> None:
    inventory = [
        {"name": "Code.exe", "path": r"C:\VS Code\Code.exe", "window_titles": ["main.py"]},
        {"name": "code.exe", "path": r"C:\VS Code\Code.exe", "window_titles": []},
        {"name": "anydesk.exe", "path": r"C:\AnyDesk\anydesk.exe", "window_titles": []},
        {"name": "Spotify.exe", "path": r"C:\Spotify\Spotify.exe", "window_titles": []},
    ]
    found = rows(
        [
            event(
                1, "BLOCKED_PROCESS_DETECTED", 5, pid=9, name="anydesk.exe", already_running=True
            ),
            event(2, "APPLICATION_FOCUS_CHANGE", 50, apps=["Spotify.exe"], duration_ms=4_000),
        ],
        inventory,
    )
    assert sorted(run.name for run in found) == ["Code.exe", "Spotify.exe", "anydesk.exe"]
    assert background(found) == []
