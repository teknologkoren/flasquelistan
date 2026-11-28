import pathlib
from contextlib import contextmanager

import pytest
from babel.messages.mofile import write_mo
from babel.messages.pofile import read_po

from flasquelistan import factory, models


def _compile_translations():
    """Compile gettext catalogs so the locale tests see translated pages.

    The compiled .mo files are gitignored, so fresh checkouts (CI included)
    have none and Flask-Babel would silently fall back to the msgids.
    """
    root = pathlib.Path(__file__).parent.parent / 'flasquelistan' / 'translations'
    for po_path in root.glob('*/LC_MESSAGES/messages.po'):
        mo_path = po_path.with_suffix('.mo')
        if not mo_path.exists() or mo_path.stat().st_mtime < po_path.stat().st_mtime:
            with open(po_path, 'rb') as f:
                catalog = read_po(f)
            with open(mo_path, 'wb') as f:
                write_mo(f, catalog)


_compile_translations()

BROWSER_TESTS_DIR = pathlib.Path(__file__).parent.resolve() / 'browser'


def _wants_browser_tests(config):
    """Browser tests are opt-in so plain `pytest` stays fast and works without a
    browser. They run when `-m` is passed or a path inside `tests/browser/` is
    targeted explicitly."""
    args = config.invocation_params.args
    if any(a == '-m' or (a.startswith('-m') and not a.startswith('--')) for a in args):
        return True

    invocation_dir = pathlib.Path(config.invocation_params.dir)
    for arg in args:
        if arg.startswith('-'):
            continue
        path_part = arg.split('::', 1)[0]
        if not path_part:
            continue
        resolved = (invocation_dir / path_part).resolve()
        if resolved == BROWSER_TESTS_DIR or BROWSER_TESTS_DIR in resolved.parents:
            return True
    return False


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    for item in items:
        item_path = pathlib.Path(item.path).resolve()
        if BROWSER_TESTS_DIR in item_path.parents:
            item.add_marker(pytest.mark.browser)

    if _wants_browser_tests(config):
        return

    kept = []
    deselected = []
    for item in items:
        if item.get_closest_marker('browser') is not None:
            deselected.append(item)
        else:
            kept.append(item)
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = kept

# Base config shared by all test apps. Test modules that need extra
# settings compose with it: `{**BASE_TEST_CONFIG, ...overrides...}`.
BASE_TEST_CONFIG = {
    # Use an in-memory database for faster test execution.
    'SQLALCHEMY_DATABASE_URI': 'sqlite:///:memory:',
    # Disable CSRF in unit tests.
    'WTF_CSRF_ENABLED': False,
    'TESTING': True,
}


@contextmanager
def fresh_database(app):
    """Push an app context and give the test a clean database.

    Creating an app is slow (~0.2 s), so test apps are created once per
    session/module and each test instead gets a cheap drop_all/create_all
    reset on the in-memory database.
    """
    with app.app_context():
        models.db.drop_all()
        models.db.create_all()
        yield app
        models.db.session.remove()


@pytest.fixture(scope='session')
def _app():
    """The Flask app, created once per test session."""
    return factory.create_app(BASE_TEST_CONFIG)


@pytest.fixture
def app(_app):
    """The session app, with a fresh database for every test."""
    with fresh_database(_app) as app:
        yield app


@pytest.fixture
def client(app):
    return app.test_client()
