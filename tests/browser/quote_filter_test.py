"""Browser tests for live quote search (static/js/quoteFilter.js)."""
import datetime
import re

import pytest
from playwright.sync_api import expect

from flasquelistan import models

FAKE_NOW = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)


def _pause_clock(page):
    # Install earlier than FAKE_NOW so a Date.now() read between calls cannot
    # advance the fake clock past the pause target.
    page.clock.install(time=FAKE_NOW - datetime.timedelta(seconds=60))
    page.clock.pause_at(FAKE_NOW)


@pytest.fixture
def quotes(app):
    items = [
        models.Quote(
            id=1,
            text='Glögg på körmiddag är bäst!',
            who='Åsa Öberg',
            timestamp=datetime.datetime(2025, 10, 15, 19, 30),
        ),
        models.Quote(
            id=11,
            text='Vi sjunger i ost och väst.',
            who='Bertil Berg',
            timestamp=datetime.datetime(2024, 3, 2, 12, 0),
        ),
        models.Quote(
            id=12,
            text='Sista kvällen på turnén.',
            who=None,  # exercises missing .quote-who element in quoteFilter.js
            timestamp=datetime.datetime(2023, 5, 20, 21, 0),
        ),
    ]
    models.db.session.add_all(items)
    models.db.session.commit()
    return items


def _quote_card(page, quote_id):
    return page.locator(f'#quote-{quote_id}')


def test_filter_by_text_accents_author_date_id_and_empty_state(quotes, logged_in_page):
    page = logged_in_page
    page.goto('/quotes/')

    box = page.locator('#quote-filter-box')
    search = page.locator('#quote-filter')
    status = page.locator('#quote-filter-status')
    empty = page.locator('#quote-filter-empty')

    expect(box).to_be_visible()
    expect(status).to_have_text('')
    expect(empty).to_be_hidden()

    # Accents and case are ignored.
    search.fill('GLOGG')
    expect(_quote_card(page, 1)).to_be_visible()
    expect(_quote_card(page, 11)).to_be_hidden()
    expect(_quote_card(page, 12)).to_be_hidden()
    expect(status).to_have_text('Visar 1 av 3 citat')
    expect(empty).to_be_hidden()

    # Author name matches, while the leading "– " dash from the template does not.
    search.fill('asa oberg')
    expect(_quote_card(page, 1)).to_be_visible()
    expect(_quote_card(page, 11)).to_be_hidden()
    search.fill('– Åsa')
    expect(status).to_have_text('Visar 0 av 3 citat')
    expect(empty).to_be_visible()

    # Formatted date text is searchable.
    search.fill('oktober 2025')
    expect(_quote_card(page, 1)).to_be_visible()
    expect(_quote_card(page, 11)).to_be_hidden()
    expect(_quote_card(page, 12)).to_be_hidden()

    # #N matches quote N exactly, not #11 or #12.
    search.fill('#1')
    expect(_quote_card(page, 1)).to_be_visible()
    expect(_quote_card(page, 11)).to_be_hidden()
    expect(_quote_card(page, 12)).to_be_hidden()
    expect(status).to_have_text('Visar 1 av 3 citat')

    # Unmatched query reveals the empty-state notice.
    search.fill('inget som matchar')
    expect(status).to_have_text('Visar 0 av 3 citat')
    expect(empty).to_be_visible()


def test_url_query_applied_on_load_debounced_updates_and_reload(quotes, logged_in_page):
    page = logged_in_page
    _pause_clock(page)
    page.goto('/quotes/?q=glogg')

    search = page.locator('#quote-filter')
    expect(search).to_have_value('glogg')
    expect(_quote_card(page, 1)).to_be_visible()
    expect(_quote_card(page, 11)).to_be_hidden()
    expect(_quote_card(page, 12)).to_be_hidden()

    # Typing filters immediately; a second keystroke before 300 ms restarts the timer.
    search.fill('os')
    expect(_quote_card(page, 11)).to_be_visible()
    expect(_quote_card(page, 1)).to_be_hidden()
    page.clock.run_for(200)
    expect(page).to_have_url(re.compile(r'/quotes/\?q=glogg$'))

    search.fill('ost')
    page.clock.run_for(200)
    # 400 ms after 'os', but only 200 ms after 'ost': URL still hasn't updated.
    expect(page).to_have_url(re.compile(r'/quotes/\?q=glogg$'))

    page.clock.run_for(100)
    expect(page).to_have_url(re.compile(r'/quotes/\?q=ost$'))

    # The updated query survives a reload.
    page.reload()
    expect(search).to_have_value('ost')
    expect(_quote_card(page, 11)).to_be_visible()
    expect(_quote_card(page, 1)).to_be_hidden()

    # Clearing via typing removes ?q= after the debounce.
    search.fill('   ')
    expect(_quote_card(page, 1)).to_be_visible()
    page.clock.run_for(300)
    expect(page).to_have_url(re.compile(r'/quotes/$'))


def test_pagehide_flushes_pending_url_update_before_navigation(quotes, logged_in_page):
    page = logged_in_page
    _pause_clock(page)
    page.goto('/quotes/')

    search = page.locator('#quote-filter')
    search.fill('glogg')
    expect(_quote_card(page, 1)).to_be_visible()
    expect(_quote_card(page, 11)).to_be_hidden()
    expect(page).to_have_url(re.compile(r'/quotes/$'))

    # Navigate away before the 300 ms timer fires; pagehide must flush ?q=.
    page.goto('/')
    page.go_back()

    expect(page).to_have_url(re.compile(r'/quotes/\?q=glogg$'))
    expect(search).to_have_value('glogg')
    expect(_quote_card(page, 1)).to_be_visible()
    expect(_quote_card(page, 11)).to_be_hidden()


def test_back_and_forward_keep_filter_in_sync(quotes, logged_in_page):
    page = logged_in_page
    _pause_clock(page)
    page.goto('/quotes/')
    page.evaluate('window.__sameDocument = true')

    # Click a same-page permalink to push a second history entry without reloading,
    # then replace that entry with ?q=glogg via the search box.
    _quote_card(page, 11).locator('.quote-left a').click()
    expect(page).to_have_url(re.compile(r'/quotes/#quote-11$'))

    search = page.locator('#quote-filter')
    search.fill('glogg')
    page.clock.run_for(300)
    expect(page).to_have_url(re.compile(r'/quotes/\?q=glogg$'))
    expect(_quote_card(page, 1)).to_be_visible()
    expect(_quote_card(page, 11)).to_be_hidden()

    # Same-document popstate on Back restores the unfiltered state.
    page.go_back()
    expect(page).to_have_url(re.compile(r'/quotes/$'))
    assert page.evaluate('window.__sameDocument') is True
    expect(search).to_have_value('')
    expect(_quote_card(page, 1)).to_be_visible()
    expect(_quote_card(page, 11)).to_be_visible()
    expect(_quote_card(page, 12)).to_be_visible()

    # Same-document popstate on Forward re-applies ?q=glogg.
    page.go_forward()
    expect(page).to_have_url(re.compile(r'/quotes/\?q=glogg$'))
    assert page.evaluate('window.__sameDocument') is True
    expect(search).to_have_value('glogg')
    expect(_quote_card(page, 1)).to_be_visible()
    expect(_quote_card(page, 11)).to_be_hidden()

    # Typing and navigating Back within 300 ms cancels the pending timer in readUrl(),
    # so it cannot overwrite the entry we returned to with a stale ?q=.
    search.fill('ost')
    page.go_back()
    expect(page).to_have_url(re.compile(r'/quotes/$'))
    page.clock.run_for(300)
    expect(page).to_have_url(re.compile(r'/quotes/$'))
    expect(search).to_have_value('')


def test_enter_escape_clear_and_permalink_hash_preservation(quotes, logged_in_page):
    page = logged_in_page
    _pause_clock(page)
    page.goto('/quotes/')

    search = page.locator('#quote-filter')
    clear_btn = page.locator('#clear-quote-filter')

    # Enter blurs the search box without clearing the filter.
    search.click()
    search.fill('glogg')
    page.clock.run_for(300)
    expect(page).to_have_url(re.compile(r'/quotes/\?q=glogg$'))
    search.press('Enter')
    expect(search).not_to_be_focused()
    expect(search).to_have_value('glogg')
    expect(_quote_card(page, 11)).to_be_hidden()

    # Escape clears a non-empty search and drops ?q= immediately.
    search.click()
    search.press('Escape')
    expect(search).to_have_value('')
    expect(page).to_have_url(re.compile(r'/quotes/$'))
    expect(_quote_card(page, 11)).to_be_visible()

    # "Rensa" clears the search without refocusing the input.
    search.fill('ost')
    page.clock.run_for(300)
    expect(page).to_have_url(re.compile(r'/quotes/\?q=ost$'))
    clear_btn.click()
    expect(search).to_have_value('')
    expect(search).not_to_be_focused()
    expect(page).to_have_url(re.compile(r'/quotes/$'))
    expect(_quote_card(page, 1)).to_be_visible()

    # With an empty box on a hash permalink, neither "Rensa" nor Escape drops #quote-11.
    page.goto('/quotes/#quote-11')
    expect(page).to_have_url(re.compile(r'/quotes/#quote-11$'))
    clear_btn.click()
    expect(page).to_have_url(re.compile(r'/quotes/#quote-11$'))
    search.click()
    search.press('Escape')
    expect(page).to_have_url(re.compile(r'/quotes/#quote-11$'))


def test_permalink_lands_on_target_quote_and_search_drops_hash(app, logged_in_page):
    """End-to-end check that a mid-list permalink lands aligned at the top of
    the viewport (not offset by the revealed search box), a hidden permalink
    target is not scrolled to, and starting a search drops the hash.

    Note: headless Chromium runs deferred scripts before its initial fragment
    scroll, so this checks the end-to-end permalink alignment rather than
    isolating quoteFilter.js's scrollIntoView() fallback from native scrolling."""
    base_time = datetime.datetime(2025, 1, 1, 12, 0)
    models.db.session.add_all([
        models.Quote(
            id=i,
            text=f'Citat nummer {i} med lite extra text för att fylla sidan.',
            who=f'Talare {i}',
            timestamp=base_time + datetime.timedelta(days=i),
        )
        for i in range(1, 31)
    ])
    models.db.session.commit()

    page = logged_in_page
    _pause_clock(page)
    page.goto('/quotes/#quote-15')
    expect(page.locator('#quote-filter-box')).to_be_visible()

    # Mid-list #quote-15 should align right at the top of the viewport.
    metrics = page.evaluate("""() => {
        const rect = document.getElementById('quote-15').getBoundingClientRect();
        return { scrollY: window.scrollY, top: rect.top };
    }""")
    assert metrics['scrollY'] > 0
    assert abs(metrics['top']) < 5

    # Starting a search drops the #quote-15 hash once the URL updates.
    page.locator('#quote-filter').fill('nummer 15')
    page.clock.run_for(300)
    expect(page).to_have_url(re.compile(r'/quotes/\?q=nummer\+15$'))

    # When ?q= hides the hash target, the page stays at the top.
    page.goto('/quotes/?q=nummer+29#quote-15')
    expect(_quote_card(page, 29)).to_be_visible()
    expect(_quote_card(page, 15)).to_be_hidden()
    assert page.evaluate('window.scrollY') == 0


def test_no_js_keeps_quote_filter_box_hidden(quotes, logged_in_user, new_context, login_as):
    context = new_context(java_script_enabled=False)
    page = context.new_page()
    login_as(page, logged_in_user)
    page.goto('/quotes/')

    expect(page.locator('#quote-filter-box')).to_be_hidden()
    expect(_quote_card(page, 1)).to_be_visible()
    expect(_quote_card(page, 11)).to_be_visible()
    expect(_quote_card(page, 12)).to_be_visible()
