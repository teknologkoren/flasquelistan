"""Fixtures for browser tests: live Flask server, fresh file-backed SQLite DB,
automatic Chrome/Chromium discovery, and login helpers."""
import pathlib
import re
import shutil
import sys
import threading

import pytest
from werkzeug.serving import make_server

from flasquelistan import factory, models
from tests.conftest import BASE_TEST_CONFIG, fresh_database
from tests.helpers import make_user


@pytest.fixture(scope='session')
def browser_type_launch_args(browser_type_launch_args, browser_type):
    """Use Playwright's bundled Chromium when installed, otherwise fall back to
    a system Chrome/Chromium (e.g. the Chrome preinstalled on GitHub's
    ubuntu-latest runners) so running browser tests needs no extra download."""
    if (
        browser_type.name != 'chromium'
        or 'channel' in browser_type_launch_args
        or 'executable_path' in browser_type_launch_args
        or pathlib.Path(browser_type.executable_path).exists()
    ):
        return browser_type_launch_args

    if (
        sys.platform != 'linux'
        or shutil.which('google-chrome')
        or shutil.which('google-chrome-stable')
        or pathlib.Path('/opt/google/chrome/chrome').exists()
    ):
        return {**browser_type_launch_args, 'channel': 'chrome'}

    for binary in ('chromium', 'chromium-browser'):
        path = shutil.which(binary)
        if path:
            return {**browser_type_launch_args, 'executable_path': path}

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
    })
    yield app
    with app.app_context():
        models.db.engine.dispose()


@pytest.fixture(scope='session')
def live_server(_browser_app):
    """Run the test Flask app on an ephemeral localhost port in a thread."""
    server = make_server('127.0.0.1', 0, _browser_app, threaded=True)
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
def app(_browser_app, live_server):
    """Fresh database for every browser test. Autouse ensures it is created
    before browser contexts open and torn down after they close."""
    with fresh_database(_browser_app) as test_app:
        yield test_app


@pytest.fixture
def page_errors():
    """Uncaught JavaScript exceptions collected on the default `page`."""
    return []


@pytest.fixture
def page(page, page_errors):
    page.on('pageerror', lambda err: page_errors.append(err))
    yield page
    assert not page_errors, f'Uncaught page errors: {page_errors}'


@pytest.fixture
def login_as():
    """Log in an existing user through the real /login form on any Page."""
    def _login(page, user, password='solidsnake'):
        page.goto('/login')
        page.locator('input[name="email"]').fill(user.email)
        page.locator('input[name="password"]').fill(password)
        page.locator('.login form button').click()
        page.wait_for_url(re.compile(r'/$'))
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
    user = make_user(is_admin=True, balance=50000)
    user.password = 'solidsnake'
    models.db.session.commit()
    return user


@pytest.fixture
def admin_page(page, admin_user, login_as):
    login_as(page, admin_user)
    return page
