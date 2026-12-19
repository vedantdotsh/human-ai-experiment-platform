"""Run from backend with python -m tests.smoke_reconnect and local PostgreSQL tools."""

import asyncio
import csv
import io
import json
import multiprocessing
import os
import secrets
import socket
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory


def receive(connection, kind, **expected):
    message = connection.receive_json()
    assert message["type"] == kind, (kind, message)
    for key, value in expected.items():
        assert message[key] == value, (key, value, message)
    return message


def play(client, sockets):
    login = client.post("/api/admin/login", json={"password": os.environ["ADMIN_PASSWORD"]})
    login.raise_for_status()
    admin = {"Authorization": "Bearer " + login.json()["token"]}
    created = client.post("/api/admin/rooms", headers=admin, json={
        "name": "Reconnect check", "humans": 3, "ai": 0, "chat_seconds": 60, "vote_seconds": 60,
    })
    created.raise_for_status()
    room = created.json()
    room_path = f"/api/admin/rooms/{room['id']}"

    def connect(token=None):
        joined = client.post("/api/join", json={"code": room["code"], "seat_token": token})
        joined.raise_for_status()
        issued = joined.json()["seat_token"]
        assert token is None or token == issued
        return issued, sockets.enter_context(client.websocket_connect(f"/api/ws?token={issued}"))

    def export(view):
        response = client.get(f"{room_path}/export.csv?view={view}", headers=admin)
        response.raise_for_status()
        return list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))

    seats = [connect() for _ in range(3)]
    players = {}
    tokens = {}
    for token, connection in seats:
        receive(connection, "session.snapshot", phase_seq=0, own_label=None)
        receive(connection, "phase.changed", phase_seq=1, phase="discussion")
        label = receive(connection, "session.snapshot", phase_seq=1)["own_label"]
        players[label] = connection
        tokens[label] = token
    labels = ["Player A", "Player B", "Player C"]
    assert sorted(players) == labels
    first, second, third = labels
    run, = client.get(room_path, headers=admin).json()["runs"]
    session_path = f"/api/admin/sessions/{run['id']}"

    def wait_for_connections(expected):
        limit = time.monotonic() + 2
        while True:
            response = client.get(session_path, headers=admin)
            response.raise_for_status()
            detail = response.json()
            connected = {row["label"] for row in detail["participants"] if row["connected"]}
            if connected == expected:
                return detail
            if time.monotonic() >= limit:
                raise AssertionError((expected, connected))
            time.sleep(0.01)

    text = "Ready for the vote?"
    players[first].send_json({"type": "message.send", "text": text, "expected_phase_seq": 1})
    for connection in players.values():
        receive(connection, "message.created", number=1, author=first, text=text)

    totals = [{first: 1, second: 2, third: 0}, {first: 1, second: 0, third: 2}]
    ballots = []
    for round_number, targets in enumerate(((second, first, second), (third, third, first)), 1):
        phase = round_number * 2
        ended = client.post(f"{session_path}/end-phase", headers=admin)
        assert ended.status_code == 204, ended.text
        deadline, = {
            receive(connection, "phase.changed", phase_seq=phase, phase="voting")["deadline"]
            for connection in players.values()
        }
        assert deadline is not None
        for count, (voter, target) in enumerate(zip(labels, targets), 1):
            vote = {"type": "vote.submit", "target": target, "expected_phase_seq": phase}
            players[voter].send_json(vote)
            receive(players[voter], "vote.recorded", round=round_number, target=target)
            ballots.append((str(round_number), voter, target))
            for connection in players.values():
                receive(connection, "vote.progress", round=round_number, ballots_cast=count)
            if round_number == 1 and voter == first:
                players[first].close()
                detail = wait_for_connections({second, third})
                seat = next(row for row in detail["participants"] if row["label"] == first)
                assert seat["claimed"] and not seat["connected"]
                _, players[first] = connect(tokens[first])
                restored = receive(players[first], "session.snapshot", phase_seq=phase,
                                   own_label=first, own_vote=second, ballots_cast=1,
                                   deadline=deadline)
                assert [item["text"] for item in restored["messages"]] == [text]
                players[first].send_json(vote | {"target": third})
                receive(players[first], "action.rejected", action="vote.submit", reason="already_voted")
        for connection in players.values():
            receive(connection, "phase.changed", phase_seq=phase + 1)
            if round_number == 1:
                receive(connection, "vote.summary", totals=totals[0])
            else:
                receive(connection, "results.ready", winner=third, totals=totals[1])

    for connection in players.values():
        connection.close()
    finished = wait_for_connections(set())
    assert finished["status"] == "completed" and finished["winner"] == third
    assert finished["totals"] == {"round1": totals[0], "round2": totals[1]}
    events = export("events")
    assert [int(row["seq"]) for row in events] == list(range(1, 19))
    assert {row["run_id"] for row in events} == {run["id"]}
    assert [row["event_type"] for row in events] == [
        "phase_change", "join", "join", "join", "phase_change", "message", "phase_change",
        "vote", "disconnect", "join", "vote", "vote", "phase_change", "phase_change",
        "vote", "vote", "vote", "phase_change",
    ]
    assert events[5]["text"] == text
    assert events[8]["player"] == events[9]["player"] == first
    assert json.loads(events[9]["details"]) == {"reconnect": True}
    votes = [row for row in events if row["event_type"] == "vote"]
    assert [(row["round"], row["player"], row["vote_target"]) for row in votes] == ballots
    assert all(row["voided"] == "false" and row["source"] == "human" for row in votes)
    summary, = export("runs")
    assert summary["run_id"] == run["id"] and summary["status"] == "completed"
    assert summary["humans_joined"] == summary["round1_ballots"] == summary["round2_ballots"] == "3"
    assert summary["restarts"] == summary["voided_ballots"] == "0"
    assert summary["winner"] == third and summary["decided_by"] == "vote2"
    assert [json.loads(summary[key]) for key in ("round1_totals", "round2_totals")] == totals
    print("Reconnect passed: 3 seats, 2 rounds, 6 ballots, 18 events, both CSV views agree.")


def replay(port, password):
    from fastapi.testclient import TestClient

    for name in tuple(os.environ):
        if name.startswith("PG"):
            del os.environ[name]
    os.environ["DATABASE_URL"] = f"postgresql://replay:{password}@127.0.0.1:{port}/postgres"
    os.environ["CONFIG_PATH"] = str(Path(__file__).resolve().parents[2] / "config.yml")
    os.environ["ADMIN_PASSWORD"] = secrets.token_urlsafe(24)
    from app.main import app

    with TestClient(app, backend_options={"loop_factory": asyncio.SelectorEventLoop}) as client:
        with ExitStack() as sockets:
            play(client, sockets)


def smoke():
    if not __debug__:
        raise RuntimeError("Run without -O so assertions are enabled")
    with TemporaryDirectory(prefix="experiment-") as temp:
        data = Path(temp) / "data"
        password = secrets.token_hex(24)
        password_file = Path(temp) / "password"
        password_file.write_text(password, encoding="ascii")
        subprocess.run(["initdb", "-D", data, "-U", "replay", "-A", "scram-sha-256",
                        "--pwfile", password_file, "--no-sync", "--locale=C", "-E", "UTF8"],
                       check=True, stdout=subprocess.DEVNULL)
        password_file.unlink()
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        control = ["pg_ctl", "-D", data, "-w", "-s"]
        subprocess.run(control + ["-l", Path(temp) / "postgres.log", "-o",
                                  f"-h 127.0.0.1 -p {port}", "start"], check=True)
        try:
            worker = multiprocessing.get_context("spawn").Process(target=replay, args=(port, password))
            worker.start()
            worker.join(timeout=45)
            if worker.is_alive():
                worker.terminate()
                worker.join()
                raise TimeoutError("The two-round replay did not finish in 45 seconds")
            if worker.exitcode:
                raise SystemExit(worker.exitcode)
        finally:
            subprocess.run(control + ["-m", "fast", "stop"], check=True)


if __name__ == "__main__":
    smoke()
