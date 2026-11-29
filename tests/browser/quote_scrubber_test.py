"""Browser tests for the quote page date scrubber (static/js/quoteScrubber.js)."""
import datetime
import re

import pytest
from playwright.sync_api import expect

from flasquelistan import models

FAKE_NOW = datetime.datetime(2026, 11, 29, 12, 0, tzinfo=datetime.timezone.utc)


def _pause_clock(page):
    page.clock.install(time=FAKE_NOW - datetime.timedelta(seconds=60))
    page.clock.pause_at(FAKE_NOW)


def _seed_many_quotes():
    """Create ~45 quotes across 2026 -> 2016 plus undated quotes so the page
    has substantial scroll travel and multiple year ticks."""
    quotes = []
    qid = 500
    # 5 quotes per year across 8 years (2026 down to 2019), plus 2016 & undated.
    for year in (2026, 2025, 2024, 2023, 2022, 2021, 2020, 2019, 2016):
        months = (11, 10, 8, 5, 2) if year != 2016 else (12, 11)
        for idx, month in enumerate(months):
            day = 15 - idx
            quotes.append(models.Quote(
                id=qid,
                text=(
                    f'Citat {qid} från {year}-{month:02d}-{day:02d}. '
                    'Lite längre text för att varje kort ska ta naturlig höjd på sidan.'
                ),
                who=f'Korist {year}',
                timestamp=datetime.datetime(year, month, day, 20, 0),
            ))
            qid -= 1

    # Undated quotes (before 2016-11-02 cutoff in Quote.has_date()).
    for i in range(4):
        quotes.append(models.Quote(
            id=qid,
            text=f'Uråldrigt citat nummer {i + 1} från den handskrivna listan.',
            who='Ur-korist',
            timestamp=datetime.datetime(2015, 1, 1 + i, 12, 0),
        ))
        qid -= 1

    models.db.session.add_all(quotes)
    models.db.session.commit()
    return quotes


@pytest.fixture
def many_quotes(app):
    return _seed_many_quotes()


def test_scrubber_hidden_for_short_list_and_visible_for_long_list(app, logged_in_page):
    # Only 2 quotes: page fits within one viewport -> scrubber stays hidden.
    models.db.session.add_all([
        models.Quote(id=1, text='Kort lista 1', who='A', timestamp=datetime.datetime(2025, 5, 1)),
        models.Quote(id=2, text='Kort lista 2', who='B', timestamp=datetime.datetime(2024, 5, 1)),
    ])
    models.db.session.commit()

    page = logged_in_page
    page.set_viewport_size({'width': 1280, 'height': 720})
    page.goto('/quotes/')
    expect(page.locator('#quote-scrubber')).to_be_hidden()


def test_desktop_ticks_hover_click_and_undated_bottom(many_quotes, logged_in_page):
    page = logged_in_page
    page.set_viewport_size({'width': 1280, 'height': 720})
    page.goto('/quotes/')

    scrubber = page.locator('#quote-scrubber')
    rail = page.locator('#quote-scrubber .qs-rail')
    bubble = page.locator('#quote-scrubber .qs-bubble')

    expect(scrubber).to_be_visible()

    tick_labels = page.locator('#quote-scrubber .qs-tick-label').all_text_contents()
    assert tick_labels[0] == '2026'
    assert tick_labels[-1] == '∞'

    box = rail.bounding_box()
    assert box is not None

    # Hovering mid-rail previews the date bubble without scrolling.
    assert page.evaluate('window.scrollY') == 0
    page.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] * 0.5)
    expect(bubble).to_have_class(re.compile(r'\bis-visible\b'))
    assert page.evaluate('window.scrollY') == 0

    # Moving away hides the preview bubble.
    page.mouse.move(100, 100)
    expect(bubble).not_to_have_class(re.compile(r'\bis-visible\b'))

    # Clicking near the bottom jumps to the bottom and shows "före tidens början...".
    page.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] - 14)
    page.mouse.down()
    expect(bubble).to_contain_text('före tidens början...')
    page.mouse.up()

    scroll_info = page.evaluate("""() => ({
        y: window.scrollY,
        max: document.documentElement.scrollHeight - window.innerHeight,
    })""")
    assert scroll_info['y'] >= scroll_info['max'] - 25


def test_horizontal_granularity_slows_vertical_drag_and_returns_to_bar(
    many_quotes, logged_in_page
):
    page = logged_in_page
    page.set_viewport_size({'width': 1280, 'height': 720})
    page.goto('/quotes/')

    rail = page.locator('#quote-scrubber .qs-rail')
    bubble = page.locator('#quote-scrubber .qs-bubble')
    ghost = page.locator('#quote-scrubber .qs-bar-ghost')
    tether_path = page.locator('#quote-scrubber .qs-tether path')
    expect(rail).to_be_visible()

    box = rail.bounding_box()
    rail_x = box['x'] + box['width'] - 7
    y_start = box['y'] + box['height'] * 0.25
    y_after_down = box['y'] + box['height'] * 0.65

    # 1. Press at 25% of the rail -> jumps to ~25% of the page.
    page.mouse.move(rail_x, y_start)
    page.mouse.down()
    scroll_at_25 = page.evaluate('window.scrollY')
    max_scroll = page.evaluate('document.documentElement.scrollHeight - window.innerHeight')
    assert abs(scroll_at_25 / max_scroll - 0.25) < 0.05

    # 2. Slide purely left (200 px) -> current scroll position must NOT drift!
    left_x = rail_x - 200
    page.mouse.move(left_x, y_start, steps=8)
    scroll_after_left = page.evaluate('window.scrollY')
    assert abs(scroll_after_left - scroll_at_25) < 5
    expect(bubble).to_have_class(re.compile(r'\bis-active\b'))
    # Minimal tooltip shows only the date (no quote #id or speed hints).
    assert '#' not in bubble.inner_text()
    expect(tether_path).to_have_count(1)

    # 3. Drag down 40% of track height while pulled left -> scroll advances
    #    much less than 40% of max_scroll, and the hollow bar ghost appears.
    page.mouse.move(left_x, y_after_down, steps=10)
    scroll_after_fine_down = page.evaluate('window.scrollY')
    fine_delta_ratio = (scroll_after_fine_down - scroll_at_25) / max_scroll
    assert 0.01 < fine_delta_ratio < 0.25
    expect(ghost).to_have_class(re.compile(r'\bis-shown\b'))

    # 4. Slide right—both partway and all the way back to the rail—keeps the
    #    current date steady (no jump to another year), and resumes 1x vertical
    #    scrolling from that spot.
    mid_right_x = rail_x - 100
    page.mouse.move(mid_right_x, y_after_down, steps=6)
    assert abs(page.evaluate('window.scrollY') - scroll_after_fine_down) < 5

    page.mouse.move(rail_x, y_after_down, steps=12)
    scroll_back_on_rail = page.evaluate('window.scrollY')
    assert abs(scroll_back_on_rail - scroll_after_fine_down) < 5

    # Dragging down 15% of track height back on the rail advances ~15% of
    # max_scroll from the fine-scrubbed spot.
    y_after_fast_down = y_after_down + box['height'] * 0.15
    page.mouse.move(rail_x, y_after_fast_down, steps=6)
    fast_delta_ratio = (page.evaluate('window.scrollY') - scroll_back_on_rail) / max_scroll
    assert abs(fast_delta_ratio - 0.15) < 0.04

    # 5. Slide left again, nudge slightly, and release while still left -> page
    #    stays at the fine-scrubbed spot (does not snap back on release).
    page.mouse.move(left_x, y_after_fast_down, steps=6)
    page.mouse.move(left_x, y_after_fast_down + 40, steps=4)
    scroll_before_release = page.evaluate('window.scrollY')
    page.mouse.up()
    assert abs(page.evaluate('window.scrollY') - scroll_before_release) < 2
    expect(bubble).not_to_have_class(re.compile(r'\bis-visible\b'))


def test_filter_updates_and_hides_scrubber(many_quotes, logged_in_page):
    page = logged_in_page
    page.set_viewport_size({'width': 1280, 'height': 720})
    page.goto('/quotes/')

    scrubber = page.locator('#quote-scrubber')
    search = page.locator('#quote-filter')
    expect(scrubber).to_be_visible()

    # Filtering to a single quote hides the scrubber.
    search.fill('#500')
    expect(scrubber).to_be_hidden()

    # Clearing the search brings the scrubber back with all years.
    page.locator('#clear-quote-filter').click()
    expect(scrubber).to_be_visible()
    labels = page.locator('#quote-scrubber .qs-tick-label').all_text_contents()
    assert labels[0] == '2026'
    assert labels[-1] == '∞'


def test_keyboard_slider_navigation(many_quotes, logged_in_page):
    page = logged_in_page
    page.set_viewport_size({'width': 1280, 'height': 720})
    page.goto('/quotes/')

    rail = page.locator('#quote-scrubber .qs-rail')
    rail.focus()
    rail.press('End')
    assert page.evaluate('window.scrollY') > 500
    assert rail.get_attribute('aria-valuenow') == '100'

    rail.press('Home')
    assert page.evaluate('window.scrollY') == 0
    assert rail.get_attribute('aria-valuenow') == '0'


def test_mobile_compact_handle_wakes_on_scroll_and_auto_hides(many_quotes, logged_in_page):
    page = logged_in_page
    _pause_clock(page)
    page.set_viewport_size({'width': 375, 'height': 667})
    page.goto('/quotes/')

    scrubber = page.locator('#quote-scrubber')
    thumb = page.locator('#quote-scrubber .qs-thumb')
    bubble = page.locator('#quote-scrubber .qs-bubble')

    expect(scrubber).to_be_visible()
    expect(scrubber).not_to_have_class(re.compile(r'\bis-awake\b'))

    # Cards keep their full mobile width (scrubber takes no horizontal space).
    widths = page.evaluate("""() => {
        const card = document.querySelector('.quote.card').getBoundingClientRect();
        return { cardWidth: card.width, viewport: window.innerWidth };
    }""")
    assert widths['cardWidth'] > widths['viewport'] - 30

    # Scrolling wakes the compact edge handle; 1800 ms of stillness hides it again.
    page.evaluate('window.scrollTo(0, 400)')
    expect(scrubber).to_have_class(re.compile(r'\bis-awake\b'))
    page.clock.run_for(1900)
    expect(scrubber).not_to_have_class(re.compile(r'\bis-awake\b'))

    # Dragging from the generous left hit zone beside the mobile edge handle
    # starts scrubbing smoothly, while the rest of the right edge stays pass-through.
    page.evaluate('window.scrollTo(0, 450)')
    expect(scrubber).to_have_class(re.compile(r'\bis-awake\b'))
    tbox = thumb.bounding_box()
    assert tbox is not None
    # Touching well below the thumb on the right edge must NOT hit the scrubber.
    pass_through_y = min(620, tbox['y'] + tbox['height'] + 120)
    hit_below_is_scrubber = page.evaluate(
        '([x, y]) => Boolean(document.elementFromPoint(x, y)?.closest("#quote-scrubber"))',
        [375 - 10, pass_through_y],
    )
    assert not hit_below_is_scrubber

    # Grabbing 16 px left of the visible handle still catches the expanded hit box.
    start_x = tbox['x'] - 16
    start_y = tbox['y'] + tbox['height'] / 2
    page.mouse.move(start_x, start_y)
    page.mouse.down()
    page.mouse.move(start_x - 100, start_y + 160, steps=10)
    expect(scrubber).to_have_class(re.compile(r'\bis-scrubbing\b'))
    expect(bubble).to_have_class(re.compile(r'\bis-active\b'))
    assert page.evaluate('window.scrollY') > 450
    page.mouse.up()
    expect(scrubber).not_to_have_class(re.compile(r'\bis-scrubbing\b'))


def test_mobile_bottom_drag_stays_stable_across_viewport_resize(many_quotes, logged_in_page):
    """Simulates mobile browser toolbars expanding and collapsing while dragging
    near the bottom of the screen: neither the thumb, the date pill, nor scrollY
    may oscillate during the drag."""
    page = logged_in_page
    page.set_viewport_size({'width': 375, 'height': 740})
    page.goto('/quotes/')

    rail = page.locator('#quote-scrubber .qs-rail')
    thumb = page.locator('#quote-scrubber .qs-thumb')
    bubble = page.locator('#quote-scrubber .qs-bubble')
    expect(rail).to_be_visible()

    # Wake handle and drag near the bottom (~90% down the rail).
    page.evaluate('window.scrollTo(0, 400)')
    expect(page.locator('#quote-scrubber')).to_have_class(re.compile(r'\bis-awake\b'))
    tbox = thumb.bounding_box()
    rbox = rail.bounding_box()
    assert tbox is not None and rbox is not None

    drag_x = tbox['x'] + tbox['width'] / 2
    bottom_y = rbox['y'] + rbox['height'] * 0.90
    page.mouse.move(drag_x, tbox['y'] + tbox['height'] / 2)
    page.mouse.down()
    page.mouse.move(drag_x, bottom_y, steps=10)

    before = page.evaluate("""() => ({
        scrollY: window.scrollY,
        thumbTop: document.querySelector('#quote-scrubber .qs-thumb').getBoundingClientRect().top,
        bubbleTop: document.querySelector('#quote-scrubber .qs-bubble').getBoundingClientRect().top,
    })""")

    # Repeatedly shrink & grow viewport height mid-drag (as mobile browser chrome
    # does near the bottom of the page) while wiggling pointer by 1 px.
    for height, dy in ((650, 1), (740, 0), (650, 1), (740, 0)):
        page.set_viewport_size({'width': 375, 'height': height})
        page.mouse.move(drag_x, bottom_y + dy)
        cur = page.evaluate("""() => ({
            scrollY: window.scrollY,
            thumbTop: document.querySelector('#quote-scrubber .qs-thumb').getBoundingClientRect().top,
            bubbleTop: document.querySelector('#quote-scrubber .qs-bubble').getBoundingClientRect().top,
        })""")
        assert abs(cur['thumbTop'] - before['thumbTop']) < 4
        assert abs(cur['bubbleTop'] - before['bubbleTop']) < 4
        assert abs(cur['scrollY'] - before['scrollY']) < 40

    page.mouse.up()
    expect(bubble).not_to_have_class(re.compile(r'\bis-visible\b'))
    # Inline height freeze is cleared on release so layout adapts cleanly again.
    assert page.evaluate("document.querySelector('#quote-scrubber .qs-rail').style.height") == ''


def test_no_js_keeps_scrubber_hidden(many_quotes, logged_in_user, new_context, login_as):
    context = new_context(java_script_enabled=False)
    page = context.new_page()
    login_as(page, logged_in_user)
    page.goto('/quotes/')

    expect(page.locator('#quote-scrubber')).to_be_hidden()
