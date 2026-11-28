"""Fixtures for browser tests: live Flask server, fresh file-backed SQLite DB,
automatic Chrome/Chromium discovery, and login helpers."""
import pathlib
import shutil
import sys
import threading
import time

import pytest
from werkzeug.serving import make_server

from flasquelistan import factory, models
from tests.conftest import BASE_TEST_CONFIG, fresh_database
from tests.helpers import make_user


class _TrackedIterable:
    """WSGI response wrapper whose close() always decrements active count once,
    even if the server closes it before starting iteration."""

    def __init__(self, iterable, on_done):
        self._iterable = iterable
        self._iterator = None
        self._on_done = on_done
        self._closed = False

    def __iter__(self):
        return self

    def __next__(self):
        if self._iterator is None:
            self._iterator = iter(self._iterable)
        try:
            return next(self._iterator)
        except StopIteration:
            self.close()
            raise
        except BaseException:
            self.close()
            raise

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            if hasattr(self._iterable, 'close'):
                self._iterable.close()
        finally:
            self._on_done()


class _RequestTracker:
    """WSGI wrapper so teardown can wait for in-flight Werkzeug worker threads
    before resetting the database or unwinding per-test mocks."""

    def __init__(self, wsgi_app):
        self._app = wsgi_app
        self._cond = threading.Condition()
        self._active = 0

    def _done(self):
        with self._cond:
            self._active -= 1
            if self._active == 0:
                self._cond.notify_all()

    def __call__(self, environ, start_response):
        with self._cond:
            self._active += 1
        try:
            iterable = self._app(environ, start_response)
        except BaseException:
            self._done()
            raise
        return _TrackedIterable(iterable, self._done)

    def wait_until_idle(self, timeout=5.0):
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._active > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(
                        f'{self._active} live_server request(s) still active after {timeout}s'
                    )
                self._cond.wait(remaining)


def _has_bundled_headless_shell(chromium_executable):
    """Check for Playwright's sibling chromium_headless_shell install across
    Linux, macOS (.app bundle), and Windows directory layouts."""
    for parent in chromium_executable.parents:
        if parent.name.startswith('chromium-'):
            shell_dir = parent.parent / parent.name.replace(
                'chromium-', 'chromium_headless_shell-', 1
            )
            return shell_dir.is_dir() and any(shell_dir.iterdir())
    return False


@pytest.fixture(scope='session')
def browser_type_launch_args(browser_type_launch_args, browser_type):
    """Use Playwright's bundled Chromium when installed, otherwise fall back to
    a system Chrome/Chromium (e.g. the Chrome preinstalled on GitHub's
    ubuntu-latest runners) so running browser tests needs no extra download."""
    if (
        browser_type.name != 'chromium'
        or 'channel' in browser_type_launch_args
        or 'executable_path' in browser_type_launch_args
    ):
        return browser_type_launch_args

    headless = browser_type_launch_args.get('headless', True)
    bundled = pathlib.Path(browser_type.executable_path)
    if headless:
        if _has_bundled_headless_shell(bundled):
            return browser_type_launch_args
        if bundled.exists():
            # Full bundled Chromium installed without the headless shell (--no-shell).
            return {**browser_type_launch_args, 'channel': 'chromium'}
    elif bundled.exists():
        return browser_type_launch_args

    if sys.platform == 'linux':
        # Playwright's channel='chrome' checks only /opt/google/chrome/chrome.
        if pathlib.Path('/opt/google/chrome/chrome').exists():
            return {**browser_type_launch_args, 'channel': 'chrome'}
        for binary in ('google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser'):
            path = shutil.which(binary)
            if path:
                return {**browser_type_launch_args, 'executable_path': path}
        # Nothing found: let Playwright print its standard install instructions.
        return browser_type_launch_args

    return {**browser_type_launch_args, 'channel': 'chrome'}


@pytest.fixture(scope='session')
def _browser_app(tmp_path_factory):
    """Flask app backed by a per-session SQLite file, with CSRF enabled so
    AJAX tokens are exercised the same way as in production."""
    db_path = tmp_path_factory.mktemp('browser-db') / 'test.sqlite'
    app = factory.create_app({
        **BASE_TEST_CONFIG,
        'SQLALCHEMY_DATABASE_URI': f'sqlite:///{db_path}',
        'WTF_CSRF_ENABLED': True,
        # Defense-in-depth: an unpatched Discord call must never leave localhost.
        'DISCORD_API_BASE_URL': 'http://127.0.0.1:0/disabled',
    })
    yield app
    with app.app_context():
        models.db.engine.dispose()


@pytest.fixture(scope='session')
def _request_tracker(_browser_app):
    return _RequestTracker(_browser_app)


@pytest.fixture(scope='session')
def live_server(_request_tracker):
    """Run the test Flask app on an ephemeral localhost port in a thread."""
    server = make_server('127.0.0.1', 0, _request_tracker, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{server.server_port}'
    server.shutdown()
    thread.join(timeout=5)
    server.server_close()


@pytest.fixture(scope='session')
def browser_context_args(browser_context_args, live_server):
    """Point relative page.goto('/...') URLs at the live server."""
    return {
        **browser_context_args,
        'base_url': live_server,
    }


@pytest.fixture(autouse=True)
def app(_browser_app, live_server, _request_tracker):
    """Fresh database for every browser test. Autouse ensures it is created
    before browser contexts open and torn down after they close."""
    with fresh_database(_browser_app) as test_app:
        yield test_app
        _request_tracker.wait_until_idle()


@pytest.fixture
def page_errors():
    """Uncaught JavaScript exceptions collected across all contexts/pages."""
    return []


@pytest.fixture
def new_context(new_context, page_errors, _request_tracker):
    """Wrap pytest-playwright's new_context to capture uncaught JS errors on
    every page/popup in any context, close contexts before draining in-flight
    server threads, and assert no uncaught JS errors occurred."""
    open_contexts = []

    def _create(**kwargs):
        context = new_context(**kwargs)
        context.on('weberror', lambda err: page_errors.append(err.error))
        open_contexts.append(context)
        context.on('close', lambda: open_contexts.remove(context) if context in open_contexts else None)
        return context

    yield _create

    for context in list(open_contexts):
        context.close()
    _request_tracker.wait_until_idle()
    assert not page_errors, f'Uncaught page errors: {page_errors}'


@pytest.fixture
def login_as(live_server):
    """Log in an existing user through the real /login form on any Page."""
    def _login(page, user, password='solidsnake'):
        page.goto('/login')
        page.locator('input[name="email"]').fill(user.email)
        page.locator('input[name="password"]').fill(password)
        page.locator('.login form button').click()
        page.wait_for_url(f'{live_server}/')
    return _login


@pytest.fixture
def logged_in_user(app):
    user = make_user(balance=50000)
    user.password = 'solidsnake'
    models.db.session.commit()
    return user


@pytest.fixture
def logged_in_page(page, logged_in_user, login_as):
    login_as(page, logged_in_user)
    return page


@pytest.fixture
def admin_user(app):
    user = make_user(email='admin@python.tld', is_admin=True, balance=50000)
    user.password = 'solidsnake'
    models.db.session.commit()
    return user


@pytest.fixture
def admin_page(page, admin_user, login_as):
    login_as(page, admin_user)
    return page
