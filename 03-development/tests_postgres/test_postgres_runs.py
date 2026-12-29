"""Runs across lost connections and row locks on PostgreSQL. [FR-02] [FR-08]"""

import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import wait_until
from sqlalchemy import create_engine, event, text
from sqlalchemy.pool import NullPool

from taskq_api.service import lease

EXECUTE_UNNAMED = b"E\x00\x00\x00\x09\x00\x00\x00\x00\x00"


class CommitCutter:
    """TCP proxy that drops the client once a reservation's COMMIT has run."""

    def __init__(self, host, port):
        self._server = (host, port)
        self.armed = False
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port = self._listener.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                client, _ = self._listener.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(client,), daemon=True).start()

    def _serve(self, client):
        with client, socket.create_connection(self._server) as server:
            cut = threading.Event()
            reader = threading.Thread(
                target=self._replies, args=(server, client, cut), daemon=True
            )
            reader.start()
            reserved = committing = False
            try:
                while data := client.recv(65536):
                    if b"active_run_id IS NULL" in data:
                        reserved = True
                    if b"commit" in data.lower():
                        committing, reserved = reserved, False
                    if self.armed and committing and EXECUTE_UNNAMED in data:
                        self.armed = False
                        cut.set()
                        server.sendall(data)
                        time.sleep(0.2)  # the server commits; nobody hears of it
                        return
                    server.sendall(data)
            except OSError:
                pass

    @staticmethod
    def _replies(server, client, cut):
        try:
            while data := server.recv(65536):
                if not cut.is_set():
                    client.sendall(data)
        except OSError:
            pass

    def close(self):
        self._listener.close()


@pytest.fixture
def cutter(db, monkeypatch):
    proxy = CommitCutter(db.url.host, db.url.port or 5432)
    url = db.url.set(host="127.0.0.1", port=proxy.port)
    monkeypatch.setenv("TASKQ_DB_URL", url.render_as_string(hide_password=False))
    yield proxy
    proxy.close()


def _run(client, task_id):
    return client.post(f"/v1/tasks/{task_id}/run").status_code


def test_pg_one_of_many_concurrent_runs_is_accepted(service):
    client = service.start(db_pool_size=10)
    task = service.task(client, "t", "sleep 1")

    with ThreadPoolExecutor(10) as pool:
        answers = list(pool.map(lambda _: _run(client, task), range(10)))

    assert sorted(answers) == [202] + [409] * 9
    wait_until(lambda: service.state(task) == ("done", False, 1))


def test_pg_result_survives_an_outage_as_the_command_ends(service):
    """CR-06: the result was lost and the task stayed ``running``."""
    client = service.start()
    task = service.task(client, "t", "sleep 0.5")
    assert _run(client, task) == 202
    wait_until(lambda: service.state(task)[0] == "running")

    service.db.refuse()
    time.sleep(2)
    service.db.accept()

    wait_until(lambda: service.state(task) == ("done", False, 1))


def test_pg_lost_commit_answer_does_not_hold_the_task(cutter, service):
    """CR-07: every later run got 409."""
    client = service.start()
    task = service.task(client, "t", "true")

    cutter.armed = True
    assert _run(client, task) == 503
    assert not cutter.armed

    wait_until(lambda: service.state(task) == ("interrupted", False, 0))
    assert _run(client, task) == 202
    wait_until(lambda: service.state(task) == ("done", False, 1))


def test_pg_shutdown_waits_for_the_row_its_own_claim_holds(service):
    """CR-07: skipping that lock left the task ``running`` for good."""
    client = service.start(max_concurrent=1, drain_timeout=0.3)
    engine = client.app.state.session_factory.kw["bind"]
    claimed = threading.Event()

    def hold_the_claim(conn, cursor, statement, parameters, context, many):
        if statement.startswith("UPDATE tasks") and "running" in str(parameters):
            claimed.set()
            time.sleep(1.5)

    event.listen(engine, "after_cursor_execute", hold_the_claim)
    task = service.task(client, "t", "sleep 5")
    assert _run(client, task) == 202
    assert claimed.wait(5)

    service.stop(client)

    wait_until(lambda: service.state(task) == ("interrupted", False, 0))


def _lease_left(service, task_id):
    """Seconds left on the task's lease, by the database clock."""
    ((left,),) = service.db.query(
        "SELECT lease_until - extract(epoch FROM clock_timestamp())"
        " FROM tasks WHERE id = :id",
        id=task_id,
    )
    return left


def test_pg_lease_is_renewed_and_only_an_expired_one_is_taken(service, monkeypatch):
    """CR-09: a task held by a server that is gone stayed held for ever."""
    monkeypatch.setattr(lease, "RENEW_EVERY", 0.2)
    client = service.start()
    task = service.task(client, "t", "sleep 1.5")
    assert _run(client, task) == 202
    time.sleep(0.8)
    assert 29.0 < _lease_left(service, task) <= 30.0
    assert _run(client, task) == 409
    wait_until(lambda: service.state(task) == ("done", False, 1))

    service.db.query(
        "UPDATE tasks SET status = 'running', active_run_id = 'gone',"
        " lease_until = 0 WHERE id = :id",
        id=task,
    )

    assert _run(client, task) == 202
    wait_until(lambda: service.state(task) == ("done", False, 2))


def _short_times(monkeypatch):
    monkeypatch.setattr(lease, "RENEW_EVERY", 0.3)
    monkeypatch.setattr(lease, "FENCE_AFTER", 2.0)


def test_pg_one_locked_row_does_not_stop_other_commands(service, monkeypatch):
    _short_times(monkeypatch)
    client = service.start()
    locked = service.task(client, "locked", "sleep 30")
    other = service.task(client, "other", "sleep 4")
    assert (_run(client, locked), _run(client, other)) == (202, 202)
    wait_until(lambda: service.state(other)[0] == "running")

    with create_engine(service.db.url, poolclass=NullPool).begin() as holder:
        holder.execute(
            text("SELECT 1 FROM tasks WHERE id = :id FOR UPDATE"), {"id": locked}
        )
        wait_until(lambda: service.state(other) == ("done", False, 1))


class Silencer:
    """TCP proxy that can stop answering the renewal connections it carries.

    Only those: the application's own pool has no network bound to test.
    """

    def __init__(self, host, port):
        self._server = (host, port)
        self._renewals = []
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port = self._listener.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                client, _ = self._listener.accept()
            except OSError:
                return
            server = socket.create_connection(self._server)
            silent = threading.Event()
            for source, sink in ((client, server), (server, client)):
                threading.Thread(
                    target=self._pump, args=(source, sink, silent), daemon=True
                ).start()

    def _pump(self, source, sink, silent):
        try:
            while data := source.recv(65536):
                if b"SKIP LOCKED" in data:
                    self._renewals.append(silent)
                if not silent.is_set():
                    sink.sendall(data)
        except OSError:
            pass

    def silence(self):
        assert self._renewals, "no renewal has gone through yet"
        for connection in self._renewals:
            connection.set()

    def close(self):
        self._listener.close()


@pytest.fixture
def silencer(db, monkeypatch):
    proxy = Silencer(db.url.host, db.url.port or 5432)
    url = db.url.set(host="127.0.0.1", port=proxy.port)
    monkeypatch.setenv("TASKQ_DB_URL", url.render_as_string(hide_password=False))
    yield proxy
    proxy.close()


def test_pg_renewal_outlives_a_connection_that_goes_silent(
    silencer, service, monkeypatch
):
    monkeypatch.setattr(lease, "RENEW_EVERY", 0.3)
    monkeypatch.setattr(lease, "FENCE_AFTER", 12.0)
    client = service.start(task_timeout="60")
    task = service.task(client, "t", "sleep 16")
    assert _run(client, task) == 202
    wait_until(lambda: service.state(task)[0] == "running")
    time.sleep(1)

    silencer.silence()

    wait_until(lambda: service.state(task)[0] != "running", limit=25)
    assert service.state(task) == ("done", False, 1)
