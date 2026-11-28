"""Browser tests for streque, progressive enhancement, and history voiding
(static/js/streque.js, static/js/common.js, static/js/history.js)."""
import datetime
import re

import pytest
from playwright.sync_api import expect

from flasquelistan import models

FAKE_NOW = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)


@pytest.fixture
def beer(app):
    article = models.Article(
        weight=1,
        name='Öl',
        value=2000,
        description='En kall öl.',
        standardglas=1.0,
        is_active=True,
    )
    models.db.session.add(article)
    models.db.session.commit()
    return article


def _observe_emma_shown(page):
    """Record whether #emma ever loses its hide-emma class."""
    page.evaluate("""() => {
        window.__emmaShown = false;
        const emma = document.getElementById('emma');
        new MutationObserver(() => {
            if (!emma.classList.contains('hide-emma')) {
                window.__emmaShown = true;
            }
        }).observe(emma, { attributes: true, attributeFilter: ['class'] });
    }""")


def test_streque_button_posts_ajax_and_updates_db(beer, logged_in_user, logged_in_page):
    page = logged_in_page
    # Install slightly before FAKE_NOW so pause_at never falls behind a clock read.
    page.clock.install(time=FAKE_NOW - datetime.timedelta(seconds=60))
    page.clock.pause_at(FAKE_NOW)
    page.evaluate('window.__sameDocument = true')

    button = page.locator(f'#usercard-{logged_in_user.id} .streque-button').first
    with page.expect_response(lambda r: r.url.endswith('/strequa')) as resp_info:
        button.click()

    resp = resp_info.value
    assert resp.status == 200
    assert resp.json() == {
        'user_id': logged_in_user.id,
        'value': -2000,
        'balance': 48000,
    }
    # Clicking stayed on the same document (no full-page reload).
    assert page.evaluate('window.__sameDocument') is True

    # Fake clock eliminates wall-clock flakiness on Emma's 1.2 s auto-hide timer.
    emma = page.locator('#emma')
    expect(emma).not_to_have_class(re.compile(r'\bhide-emma\b'))
    page.clock.run_for(1200)
    expect(emma).to_have_class(re.compile(r'\bhide-emma\b'))

    models.db.session.rollback()
    user = models.db.session.get(models.User, logged_in_user.id)
    assert user.balance == 48000
    streque = models.Streque.query.one()
    assert streque.text == 'Öl'
    assert streque.voided is False


def test_streque_error_shows_alert(beer, logged_in_user, logged_in_page):
    page = logged_in_page
    _observe_emma_shown(page)
    page.route('**/strequa', lambda route: route.fulfill(status=500, body='boom'))

    with page.expect_event('dialog') as dialog_info:
        page.locator(f'#usercard-{logged_in_user.id} .streque-button').first.click()

    dialog = dialog_info.value
    message = dialog.message
    dialog.accept()
    assert message == 'Something went wrong, reload the page and try again.'
    assert page.evaluate('window.__emmaShown') is False


def test_streque_network_error_shows_alert(beer, logged_in_user, logged_in_page):
    page = logged_in_page
    _observe_emma_shown(page)
    page.route('**/strequa', lambda route: route.abort())

    with page.expect_event('dialog') as dialog_info:
        page.locator(f'#usercard-{logged_in_user.id} .streque-button').first.click()

    dialog = dialog_info.value
    message = dialog.message
    dialog.accept()
    assert message == 'Something went wrong, reload the page and try again.'
    assert page.evaluate('window.__emmaShown') is False


def test_js_hides_no_js_notice_and_adds_stupid_buttons(logged_in_page):
    page = logged_in_page
    expect(page.locator('#stupid-buttons .no-js')).to_be_hidden()

    cat_button = page.locator('#stupid-buttons button.stupid-button', has_text='🐱')
    confetti_button = page.locator('#stupid-buttons button.stupid-button', has_text='🎉')
    expect(cat_button).to_be_visible()
    expect(confetti_button).to_be_visible()

    cat_button.click()
    expect(page.locator('img[src^="/static/images/stupid/cats/cat-"]')).to_have_count(1)

    # Exercises the vendored confetti library and confirms it runs without page errors.
    confetti_button.click()
    expect(page.locator('canvas')).to_have_count(1)


def test_no_js_shows_notice_and_streque_form_still_works(
    beer, logged_in_user, new_context, login_as
):
    context = new_context(java_script_enabled=False)
    page = context.new_page()
    login_as(page, logged_in_user)

    expect(page.locator('#stupid-buttons .no-js')).to_be_visible()

    with page.expect_response(lambda r: r.url.endswith('/strequa')) as resp_info:
        page.locator(f'#usercard-{logged_in_user.id} .streque-button').first.click()
    assert resp_info.value.status == 302

    expect(page.locator('.flashes')).to_contain_text('Öl-streque')
    models.db.session.rollback()
    user = models.db.session.get(models.User, logged_in_user.id)
    assert user.balance == 48000
    assert models.Streque.query.count() == 1


def test_history_void_button_updates_dom_and_refunds(beer, logged_in_user, logged_in_page):
    streque = logged_in_user.strequa(beer, logged_in_user)
    assert logged_in_user.balance == 48000

    page = logged_in_page
    page.goto('/history')
    page.evaluate('window.__sameDocument = true')

    card = page.locator(f'li[id="{streque.id}"]')
    with page.expect_response(lambda r: r.url.endswith('/void')) as resp_info:
        card.locator('.void-button').click()

    assert resp_info.value.status == 200
    assert page.evaluate('window.__sameDocument') is True
    expect(card.locator('.void-button')).to_have_count(0)
    expect(card).to_contain_text('Ångrad!')
    expect(card).to_have_css('opacity', '0.5')

    models.db.session.rollback()
    refreshed_streque = models.db.session.get(models.Streque, streque.id)
    refreshed_user = models.db.session.get(models.User, logged_in_user.id)
    assert refreshed_streque.voided is True
    assert refreshed_user.balance == 50000


def test_history_void_failure_shows_alert_and_keeps_button(
    beer, logged_in_user, logged_in_page
):
    streque = logged_in_user.strequa(beer, logged_in_user)

    page = logged_in_page
    page.goto('/history')

    # Void it in the database before the click so the server rejects with 400.
    streque.void_and_refund()

    card = page.locator(f'li[id="{streque.id}"]')
    with (
        page.expect_response(lambda r: r.url.endswith('/void')) as resp_info,
        page.expect_event('dialog') as dialog_info,
    ):
        card.locator('.void-button').click()

    dialog = dialog_info.value
    message = dialog.message
    dialog.accept()
    assert resp_info.value.status == 400
    assert message == 'Something went wrong, reload the page and try again.'
    expect(card.locator('.void-button')).to_be_visible()
