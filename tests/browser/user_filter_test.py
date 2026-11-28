"""Browser tests for the front-page user filter (static/js/userFilter.js)."""
import pytest
from playwright.sync_api import expect

from flasquelistan import models
from tests.helpers import make_user


@pytest.fixture
def directory(app):
    sopranos = models.Group(name='Sopraner', weight=2)
    basses = models.Group(name='Basar', weight=1)
    models.db.session.add_all([sopranos, basses])
    models.db.session.commit()

    users = {
        'asa': make_user(
            email='asa@x.tld',
            first_name='Åsa',
            last_name='Öberg',
            nickname='Sångfågeln',
            phone='0701234567',
            group_id=sopranos.id,
        ),
        'kalle': make_user(
            email='kalle@x.tld',
            first_name='Kalle',
            last_name='Karlsson',
            nickname='Bassen',
            phone='0739876543',
            group_id=basses.id,
        ),
        'erik': make_user(
            email='erik@x.tld',
            first_name='Erik',
            last_name='Ek',
            group_id=basses.id,
        ),
    }
    return {'groups': {'sopranos': sopranos, 'basses': basses}, 'users': users}


def _card(page, user):
    return page.locator(f'.group #usercard-{user.id}')


def _group(page, group):
    return page.locator(f'#group-{group.id}')


def test_filter_by_name_hides_non_matching_users_and_empty_groups(
    directory, logged_in_page
):
    page = logged_in_page
    users = directory['users']
    groups = directory['groups']
    filter_input = page.locator('#user-filter')

    filter_input.fill('karlsson')
    expect(_card(page, users['kalle'])).to_be_visible()
    expect(_card(page, users['erik'])).to_be_hidden()
    expect(_card(page, users['asa'])).to_be_hidden()
    expect(_group(page, groups['basses'])).to_be_visible()
    expect(_group(page, groups['sopranos'])).to_be_hidden()

    filter_input.fill('Erik Ek')
    expect(_card(page, users['erik'])).to_be_visible()
    expect(_card(page, users['kalle'])).to_be_hidden()
    expect(_group(page, groups['basses'])).to_be_visible()
    expect(_group(page, groups['sopranos'])).to_be_hidden()


def test_filter_ignores_diacritics(directory, logged_in_page):
    page = logged_in_page
    users = directory['users']
    filter_input = page.locator('#user-filter')

    filter_input.fill('asa')
    expect(_card(page, users['asa'])).to_be_visible()
    expect(_card(page, users['kalle'])).to_be_hidden()

    filter_input.fill('oberg')
    expect(_card(page, users['asa'])).to_be_visible()
    expect(_card(page, users['erik'])).to_be_hidden()


def test_filter_by_nickname(directory, logged_in_page):
    page = logged_in_page
    users = directory['users']
    filter_input = page.locator('#user-filter')

    filter_input.fill('sångfågeln')
    expect(_card(page, users['asa'])).to_be_visible()
    expect(_card(page, users['kalle'])).to_be_hidden()
    expect(_card(page, users['erik'])).to_be_hidden()

    filter_input.fill('bassen')
    expect(_card(page, users['kalle'])).to_be_visible()
    expect(_card(page, users['asa'])).to_be_hidden()


def test_filter_by_phone_number(directory, logged_in_page):
    page = logged_in_page
    users = directory['users']
    filter_input = page.locator('#user-filter')

    # Local Swedish format with spaces is normalized to +46...
    filter_input.fill('070 123 45')
    expect(_card(page, users['asa'])).to_be_visible()
    expect(_card(page, users['kalle'])).to_be_hidden()
    expect(_card(page, users['erik'])).to_be_hidden()

    # E.164 prefix and trailing digits both match.
    filter_input.fill('+4673987')
    expect(_card(page, users['kalle'])).to_be_visible()
    expect(_card(page, users['asa'])).to_be_hidden()

    filter_input.fill('4567')
    expect(_card(page, users['asa'])).to_be_visible()
    expect(_card(page, users['kalle'])).to_be_hidden()


@pytest.mark.parametrize('query', ['.*', '[a-z]', '(asa)', '[', '('])
def test_filter_escapes_regex_metacharacters(directory, logged_in_page, query):
    page = logged_in_page
    groups = directory['groups']

    expect(_group(page, groups['sopranos'])).to_be_visible()
    expect(_group(page, groups['basses'])).to_be_visible()

    page.locator('#user-filter').fill(query)
    expect(_group(page, groups['sopranos'])).to_be_hidden()
    expect(_group(page, groups['basses'])).to_be_hidden()


def test_clear_button_restores_all_users_and_groups(directory, logged_in_page):
    page = logged_in_page
    users = directory['users']
    groups = directory['groups']
    filter_input = page.locator('#user-filter')

    filter_input.fill('Bassen')
    expect(_group(page, groups['sopranos'])).to_be_hidden()
    expect(_card(page, users['erik'])).to_be_hidden()

    page.locator('#clear-filter').click()
    expect(filter_input).to_have_value('')
    expect(_group(page, groups['sopranos'])).to_be_visible()
    expect(_group(page, groups['basses'])).to_be_visible()
    for user in users.values():
        expect(_card(page, user)).to_be_visible()
