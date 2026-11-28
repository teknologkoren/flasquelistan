"""Browser tests for the Discord role editor (static/js/discordRoles.js)."""
from unittest import mock

import pytest
from playwright.sync_api import expect

from flasquelistan import models
from tests.fake_discord import DISCORD_CONFIG, FakeDiscord, Response
from tests.helpers import make_user


@pytest.fixture
def fake_discord(app, monkeypatch, _request_tracker):
    for key, value in DISCORD_CONFIG.items():
        monkeypatch.setitem(app.config, key, value)
    fake = FakeDiscord()
    with mock.patch('flasquelistan.discord.requests.request', side_effect=fake):
        yield fake
        # Drain any in-flight server requests before removing the Discord patch.
        _request_tracker.wait_until_idle()


@pytest.fixture
def discord_view(fake_discord):
    active = models.Group(name='Active', weight=2, active=True)
    old = models.Group(name='Old', weight=1, active=False)
    models.db.session.add_all([active, old])
    models.db.session.commit()

    make_user(
        email='anna@x.tld', first_name='Anna', last_name='Andersson',
        nickname='Majsan', group_id=active.id, discord_user_id='101',
    )
    make_user(
        email='bertil@x.tld', first_name='Bertil', last_name='Berg',
        group_id=old.id, discord_user_id='102',
    )
    make_user(
        email='cecilia@x.tld', first_name='Cecilia', last_name='Ek',
        group_id=active.id,
    )
    make_user(
        email='david@x.tld', first_name='David', last_name='Dahl',
        group_id=active.id, discord_user_id='105',
    )

    view = models.DiscordRoleView(name='Sånggrupper', exclusive=True, weight=1, roles=[
        models.DiscordRoleViewRole(role_id='role-sg1'),
        models.DiscordRoleViewRole(role_id='role-sg2'),
        models.DiscordRoleViewRole(role_id='role-sg3'),
    ])
    models.db.session.add(view)
    models.db.session.commit()
    return view


@pytest.fixture
def editor_page(discord_view, admin_page):
    admin_page.goto(f'/admin/discord/views/{discord_view.id}')
    expect(admin_page.locator('.dr-columns')).to_be_visible()
    return admin_page


def _column(page, role_name):
    return page.locator('section.dr-column', has=page.locator('.dr-role-name', has_text=role_name))


def _member_names(col):
    return col.locator('> ul.dr-members > li.dr-member .dr-name')


def test_loads_columns_members_and_pool(editor_page):
    page = editor_page

    expect(_member_names(_column(page, 'SG1'))).to_have_text(['Anna Andersson'])
    expect(_member_names(_column(page, 'SG2'))).to_have_text(['Bertil Berg'])
    expect(_member_names(_column(page, 'SG3'))).to_have_text(['Old bass'])

    # Exclusive views start with the unassigned pool open.
    pool = page.locator('details.dr-pool')
    expect(pool).to_have_attribute('open', '')
    expect(pool).to_contain_text('Cecilia Ek')
    expect(pool).to_contain_text('ej kopplad till Discord')
    expect(pool).to_contain_text('David Dahl')
    expect(pool).to_contain_text('inte med på servern')

    footer = page.locator('.dr-footer')
    expect(footer).to_contain_text('Inga ändringar')
    expect(footer.get_by_role('button', name='Granska…')).to_be_disabled()
    expect(footer.get_by_role('button', name='Ångra alla')).to_be_disabled()


def test_autocomplete_move_persists_in_local_storage_undo_and_discard(editor_page):
    page = editor_page

    # Search by nickname in SG2's add box and pick with Enter.
    sg2_input = page.locator('.dr-add[data-role="role-sg2"] input')
    sg2_input.fill('Majsan')
    option = page.locator('.dr-add[data-role="role-sg2"] .dr-autocomplete li[role="option"]').first
    expect(option).to_contain_text('Anna Andersson')
    expect(option).to_contain_text('i SG1, flyttas')
    sg2_input.press('Enter')

    sg1 = _column(page, 'SG1')
    sg2 = _column(page, 'SG2')
    expect(sg1.locator('.dr-count')).to_have_text('1 → 0')
    expect(_member_names(sg1)).to_have_count(0)
    expect(sg1.locator('.dr-removed-section .dr-name')).to_have_text(['Anna Andersson'])
    expect(sg2.locator('.dr-count')).to_have_text('1 → 2')
    expect(_member_names(sg2)).to_have_text(['Anna Andersson', 'Bertil Berg'])
    expect(sg2.locator('.dr-member.dr-added .dr-name')).to_have_text(['Anna Andersson'])
    expect(page.locator('.dr-footer')).to_contain_text('sparat i webbläsaren')

    # Pending edits survive a full page reload via localStorage.
    page.reload()
    expect(page.locator('.dr-columns')).to_be_visible()
    expect(sg1.locator('.dr-removed-section .dr-name')).to_have_text(['Anna Andersson'])
    expect(sg2.locator('.dr-member.dr-added .dr-name')).to_have_text(['Anna Andersson'])

    # Undo in exclusive mode restores SG1 without removing SG2 (flagged with +SG2).
    sg1.locator('.dr-removed-section button[aria-label="Ångra"]').click()
    expect(sg1.locator('.dr-removed-section')).to_have_count(0)
    expect(sg1.locator('.dr-member', has_text='Anna Andersson')).to_contain_text('+SG2')
    expect(sg2.locator('.dr-member.dr-added .dr-name')).to_have_text(['Anna Andersson'])

    # Dismissing the discard confirmation keeps pending edits intact.
    discard_btn = page.locator('.dr-footer').get_by_role('button', name='Ångra alla')
    dialogs = []

    def dismiss_once(dialog):
        dialogs.append(dialog.message)
        dialog.dismiss()

    page.once('dialog', dismiss_once)
    discard_btn.click()
    assert dialogs == ['Ångra alla ändringar?']
    expect(sg2.locator('.dr-member.dr-added .dr-name')).to_have_text(['Anna Andersson'])

    # Accepting the confirmation resets all pending edits.
    def accept_once(dialog):
        dialogs.append(dialog.message)
        dialog.accept()

    page.once('dialog', accept_once)
    discard_btn.click()
    assert dialogs == ['Ångra alla ändringar?', 'Ångra alla ändringar?']
    expect(page.locator('.dr-footer')).to_contain_text('Inga ändringar')
    expect(_member_names(sg1)).to_have_text(['Anna Andersson'])
    expect(_member_names(sg2)).to_have_text(['Bertil Berg'])


def test_menu_move_review_drift_warning_and_apply(fake_discord, editor_page):
    page = editor_page

    # Move Anna from SG1 to SG2 using the row popover menu.
    _column(page, 'SG1').locator('.dr-member', has_text='Anna Andersson').locator('.dr-menu-button').click()
    page.locator('.dr-menu button[role="menuitem"]', has_text='Flytta till SG2').click()

    # Meanwhile someone gives Bertil (102) SG3 in Discord before review.
    next(m for m in fake_discord.members if m['user']['id'] == '102')['roles'].append('role-sg3')

    page.locator('.dr-footer').get_by_role('button', name='Granska…').click()
    review = page.locator('dialog.dr-review')
    expect(review).to_be_visible()
    expect(review.locator('.dr-warning')).to_contain_text('Bertil Berg')

    plan_row = review.locator('tbody tr[data-key="101"]')
    expect(plan_row).to_contain_text('Anna Andersson')
    expect(plan_row.locator('.dr-minus')).to_have_text('SG1')
    expect(plan_row.locator('.dr-plus')).to_have_text('SG2')

    review.get_by_role('button', name='Bekräfta').click()
    expect(review).to_contain_text('Klart: 1 av 1 ändrade.')

    assert len(fake_discord.writes) == 1
    assert fake_discord.writes[0]['method'] == 'PATCH'
    assert fake_discord.writes[0]['user'] == '101'
    assert fake_discord.writes[0]['roles'] == ['role-active', 'role-sg2']

    review.get_by_role('button', name='Stäng').click()
    expect(review).to_have_count(0)
    expect(page.locator('.dr-footer')).to_contain_text('Inga ändringar')
    expect(_member_names(_column(page, 'SG1'))).to_have_count(0)
    expect(_member_names(_column(page, 'SG2'))).to_have_text(['Anna Andersson', 'Bertil Berg'])
    expect(_member_names(_column(page, 'SG3'))).to_have_text(['Bertil Berg', 'Old bass'])


def test_apply_partial_failure_keeps_failed_change_pending(fake_discord, editor_page):
    page = editor_page

    # Remove both Anna (101) from SG1 and Old bass (103) from SG3.
    _column(page, 'SG1').locator('.dr-member', has_text='Anna Andersson').locator('button[aria-label="Ta bort"]').click()
    _column(page, 'SG3').locator('.dr-member', has_text='Old bass').locator('button[aria-label="Ta bort"]').click()

    # First Discord write (Anna, key '101') fails; second (Old bass, key '103') succeeds.
    fake_discord.write_responses = [Response({'message': 'Missing Permissions'}, 403)]

    page.locator('.dr-footer').get_by_role('button', name='Granska…').click()
    review = page.locator('dialog.dr-review')
    expect(review).to_be_visible()
    review.get_by_role('button', name='Bekräfta').click()

    expect(review).to_contain_text('Klart: 1 av 2 ändrade.')
    expect(review.locator('.dr-error')).to_contain_text('Anna Andersson')
    expect(review.locator('.dr-error')).to_contain_text('403 error')

    review.get_by_role('button', name='Stäng').click()
    expect(review).to_have_count(0)

    # Old bass's removal was applied and retired; Anna's failed removal stays pending.
    expect(_member_names(_column(page, 'SG3'))).to_have_count(0)
    expect(_column(page, 'SG3').locator('.dr-removed-section')).to_have_count(0)
    expect(_column(page, 'SG1').locator('.dr-removed-section .dr-name')).to_have_text(['Anna Andersson'])
    expect(page.locator('.dr-footer')).to_contain_text('1 ändringar för 1 personer')


def test_toolbar_filter_highlights_matches_and_keeps_focus(editor_page):
    page = editor_page
    filter_input = page.locator('.dr-toolbar .dr-filter')

    filter_input.click()
    page.keyboard.type('majs')
    expect(filter_input).to_have_value('majs')
    expect(filter_input).to_be_focused()

    expect(page.locator('.dr-member.dr-match .dr-name')).to_have_text(['Anna Andersson'])
    expect(_column(page, 'SG2').locator('.dr-member.dr-match')).to_have_count(0)


def test_paste_dialog_headings_escape_in_search_and_apply(editor_page):
    page = editor_page

    page.locator('.dr-toolbar').get_by_role('button', name='Klistra in lista…').click()
    dialog = page.locator('dialog.dr-paste')
    expect(dialog).to_be_visible()

    dialog.locator('textarea').fill('SG1\nBertil Berg\nOkänd Person\nSG2\nAnna Andersson')

    apply_btn = dialog.get_by_role('button', name='Lägg in i vyn')
    search_input = dialog.locator('tbody input[type="search"]')
    expect(search_input).to_be_visible()
    expect(apply_btn).to_be_disabled()

    # Escape in the unmatched row's autocomplete closes the dropdown, not the dialog.
    search_input.fill('Anna')
    dropdown = dialog.locator('tbody .dr-autocomplete')
    expect(dropdown).to_be_visible()
    search_input.press('Escape')
    expect(dropdown).to_have_count(0)
    expect(dialog).to_be_visible()

    # Skipping the unmatched line unlocks applying the paste.
    dialog.locator('tbody').get_by_role('button', name='Hoppa över').click()
    expect(apply_btn).to_be_enabled()
    apply_btn.click()

    expect(dialog).to_have_count(0)
    expect(_member_names(_column(page, 'SG1'))).to_have_text(['Bertil Berg'])
    expect(_column(page, 'SG1').locator('.dr-removed-section .dr-name')).to_have_text(['Anna Andersson'])
    expect(_member_names(_column(page, 'SG2'))).to_have_text(['Anna Andersson'])
    expect(_column(page, 'SG2').locator('.dr-removed-section .dr-name')).to_have_text(['Bertil Berg'])
