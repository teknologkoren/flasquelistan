"""Browser tests for "Swisha istället" buttons (static/js/swishPay.js)."""
from urllib.parse import parse_qs, urlparse

import pytest

from tests.helpers import make_user

SWISH_PATTERN = 'https://app.swish.nu/**'


@pytest.fixture
def payee(app):
    return make_user(
        email='payee@x.tld',
        first_name='Pelle',
        last_name='Payee',
        phone='0701234567',
    )


def _stub_swish(page):
    page.route(
        SWISH_PATTERN,
        lambda route: route.fulfill(status=200, content_type='text/plain', body='swish'),
    )


def _query(url):
    parsed = urlparse(url)
    assert (parsed.scheme, parsed.netloc, parsed.path) == (
        'https', 'app.swish.nu', '/1/p/sw/'
    )
    return parse_qs(parsed.query)


def test_swish_button_builds_url_with_amount_and_message(payee, logged_in_page):
    page = logged_in_page
    _stub_swish(page)

    page.goto(f'/profile/{payee.id}/')
    page.locator('form[action="/transfer"] [name="value"]').fill('42.5')
    page.locator('form[action="/transfer"] [name="message"]').fill('  Öl & mat  ')
    with page.expect_response(SWISH_PATTERN) as resp_info:
        page.locator('.swish-pay-button').click()

    assert _query(resp_info.value.url) == {
        'sw': ['+46701234567'],
        'amt': ['42.50'],
        'cur': ['SEK'],
        'msg': ['Öl & mat'],
        'edit': ['amt,msg'],
        'src': ['url'],
    }


@pytest.mark.parametrize('amount,message', [
    ('0.50', ''),
    ('', '   '),
])
def test_swish_button_omits_small_or_empty_amount(payee, logged_in_page, amount, message):
    page = logged_in_page
    _stub_swish(page)

    page.goto(f'/profile/{payee.id}/')
    page.locator('form[action="/transfer"] [name="value"]').fill(amount)
    page.locator('form[action="/transfer"] [name="message"]').fill(message)
    with page.expect_response(SWISH_PATTERN) as resp_info:
        page.locator('.swish-pay-button').click()

    assert _query(resp_info.value.url) == {
        'sw': ['+46701234567'],
        'edit': ['amt,msg'],
        'src': ['url'],
    }


def test_standalone_transfer_page_prefills_swish_url(payee, logged_in_page):
    page = logged_in_page
    _stub_swish(page)

    page.goto(f'/profile/{payee.id}/pay?value=125&message=Fika')
    with page.expect_response(SWISH_PATTERN) as resp_info:
        page.locator('.swish-pay-button').click()

    assert _query(resp_info.value.url) == {
        'sw': ['+46701234567'],
        'amt': ['125.00'],
        'cur': ['SEK'],
        'msg': ['Fika'],
        'edit': ['amt,msg'],
        'src': ['url'],
    }


def test_swish_button_fallback_without_js(payee, logged_in_user, new_context, login_as):
    context = new_context(java_script_enabled=False)
    page = context.new_page()
    login_as(page, logged_in_user)
    _stub_swish(page)

    page.goto(f'/profile/{payee.id}/')
    page.locator('form[action="/transfer"] [name="value"]').fill('99')
    page.locator('form[action="/transfer"] [name="message"]').fill('Ignored without JS')
    with page.expect_response(SWISH_PATTERN) as resp_info:
        page.locator('.swish-pay-button').click()

    assert _query(resp_info.value.url) == {
        'sw': ['+46701234567'],
        'edit': ['amt,msg'],
        'src': ['url'],
    }
