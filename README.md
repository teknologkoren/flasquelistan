# flasquelistan

## Setting up a development environment
### uv

We use `uv` for package management, you can find an introduction and
installation instructions over [at their website](https://docs.astral.sh/uv/).

You can use `uv sync` to manually initialize or update the virtual environment,
and then activate it in your shell.

    $ uv sync
    $ source .venv/bin/activate

Once the environment is activated, you can run commands normally, such as the ones
listed in the sections below.

Alternatively, you can use `uv run <command>` to run individual commands in the
virtual environment. This will automatically make sure the environment is up to
date.

### Initializing the application

Tell Flask where the app is located:

    $ export FLASK_APP=app.py

Now you might want to create the database and populate it with some mock data:

    $ flask initdb
    $ flask populatetestdb

Create a user with admin privileges with which you can log in:

    $ flask createadmin

Run the development server with helpful debug pages when exceptions occur:

    $ FLASK_DEBUG=1 flask run

The server is now live on [http://localhost:5000](http://localhost:5000).

Keep `FLASK_DEBUG=1` for local development: outside debug mode the app links
to resized images (`.../img<width>/<filename>`) that only the production
front-end server serves (see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)), so
profile pictures and gallery images won't load.

If you haven't already created `/instance/config.py`, one is generated for you
with some sane defaults. The config in `/instance` overrides the default config
and is not checked in to git. The generated config sets the database file to be
created in `/instance`.

### Docker (optional)

You can also run the app in Docker (gunicorn with websockets, pinned Python),
with the source tree mounted and auto-reload on changes:

    $ docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build

The app is then live on [http://localhost:8000](http://localhost:8000). The
`flask` commands above work inside the container via
`docker compose exec app flask <command>`. Docker is for development only;
production does not use it (see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)).

## Testing
[Pytest](https://docs.pytest.org/en/latest/) is used for testing, tests are
located in `tests/`. Run the tests from the root directory with

    $ pytest

You can also add the -n auto flag if you want to run the tests in paralell, and the -v flag for a more verbose output:

    $ pytest -v -n auto

If you want to only run a certain set of tests you can use the -k flag to filter the tests:

    $ pytest -k quote

The JavaScript logic of the Discord role editor and the quote search has unit
tests in `tests/js/`, run with Node's built-in test runner (Node 22, no
dependencies):

    $ node --test 'tests/js/*.test.js'

Browser tests for the page JavaScript live in `tests/browser/` (Playwright
against a local test server). Plain `pytest` deselects them so unit tests stay
fast and work without a browser. Run them with:

    $ pytest -m browser

or by passing a path inside `tests/browser/`. They use Playwright's bundled
Chromium if installed (`uv run playwright install chromium`), and otherwise
fall back to system Chrome/Chromium.

### Messure test coverage
You can test the test coverage by running:

    $ coverage run -m pytest

And then show the result with:

    $ coverage report

## Documentation

- [Deploying to production](docs/DEPLOYMENT.md) — requirements, deploying, translations and the songbook
- [Maintainability roadmap](docs/ROADMAP.md) — completed and planned cleanup work
