from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock

import pytest
from django.db import connection, close_old_connections


def race(first, second):
    if connection.vendor != 'postgresql':
        pytest.skip('Requires PostgreSQL row locks')
    barrier = Barrier(2)
    connect = Lock()

    def run(action):
        close_old_connections()
        try:
            # Open sessions serially on Windows. Only the transactions should race.
            with connect, connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '5s'")
            barrier.wait(timeout=10)
            return action()
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(run, (first, second)))
