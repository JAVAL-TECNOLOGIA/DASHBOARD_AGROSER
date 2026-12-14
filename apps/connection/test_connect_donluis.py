from unittest import mock

from django.test import SimpleTestCase

from apps.connection import connect_donluis


class FakeCursor:
    def __init__(self, fails=False):
        self.fails = fails
        self.closed = False

    def execute(self, _sql):
        if self.fails:
            raise RuntimeError("sesion cerrada")

    def fetchone(self):
        return (1,)

    def close(self):
        self.closed = True


class FakeConnection:
    def __init__(self, fails=False):
        self.fails = fails
        self.closed = False

    def cursor(self):
        return FakeCursor(self.fails)

    def close(self):
        self.closed = True


class ThreadLocalConnectionTests(SimpleTestCase):
    def test_reconnects_when_existing_connection_is_stale(self):
        manager = connect_donluis.ThreadLocalConnection()
        stale = FakeConnection(fails=True)
        healthy = FakeConnection()
        manager.connection = stale

        with mock.patch.object(connect_donluis, "open_connection", return_value=healthy) as opener:
            result = manager.get_connection()

        self.assertIs(result, healthy)
        self.assertTrue(stale.closed)
        opener.assert_called_once_with(connect_donluis.connection_string)

    def test_reuses_connection_when_validation_succeeds(self):
        manager = connect_donluis.ThreadLocalConnection()
        healthy = FakeConnection()
        manager.connection = healthy

        with mock.patch.object(connect_donluis, "open_connection") as opener:
            result = manager.get_connection()

        self.assertIs(result, healthy)
        opener.assert_not_called()
