#!/usr/bin/env python3

import datetime
import re

from flask import url_for

from flasquelistan import models

from tests.helpers import logged_in


class TestQuotesPage():

    def test_status(self, client):
        with logged_in(client):
            response = client.get(url_for('quotes.index'))
            assert response.status_code == 200

    def test_empty_quotes(self, client):
        """Test with blank database"""
        with logged_in(client):
            response = client.get(url_for('quotes.index'))
            text = response.get_data(as_text=True)

            assert 'No quotes yet!' in text
            # Nothing to search or scrub, so no search box, scrubber, or scripts.
            assert 'id="quote-filter"' not in text
            assert 'quoteFilter' not in text
            assert 'id="quote-scrubber"' not in text
            assert 'quoteScrubber' not in text

    def test_scrubber_markup_and_date_attributes(self, client):
        dated = models.Quote(
            text='Dated quote',
            who='Someone',
            # 23:30 UTC rolls over to 00:30 the next day in CET; data-date must
            # match the localized .quote-when date rather than raw UTC.
            timestamp=datetime.datetime(2023, 11, 14, 23, 30),
        )
        undated = models.Quote(
            text='Ancient quote',
            who='Ancient',
            timestamp=datetime.datetime(2015, 1, 1, 12, 0),
        )
        models.db.session.add_all([dated, undated])
        models.db.session.commit()

        with logged_in(client):
            response = client.get(url_for('quotes.index'))
            text = response.get_data(as_text=True)

            assert 'quoteScrubberCore.js' in text
            assert 'quoteScrubber.js' in text
            assert re.search(r'<div id="quote-scrubber"[^>]*\shidden[\s>]', text)
            assert 'data-label-fine="Finjustering {speed}"' in text
            assert f'id="quote-{dated.id}" class="quote card" data-date="2023-11-15"' in text
            assert f'id="quote-{undated.id}" class="quote card">' in text

    def test_search_box(self, client):
        models.db.session.add(models.Quote(text="Ni!", who="Knights"))
        models.db.session.commit()

        with logged_in(client):
            response = client.get(url_for('quotes.index'))
            text = response.get_data(as_text=True)

            assert 'quoteFilterCore.js' in text
            assert 'quoteFilter.js' in text
            # Hidden until the script has set it up.
            assert re.search(r'<div id="quote-filter-box"[^>]*\shidden[\s>]', text)
            assert 'id="quote-filter"' in text
            # The count template keeps placeholders for the script to fill.
            assert 'data-template="Visar {shown} av {total} citat"' in text


class TestQuoteViews:
    """Test adding and viewing quotes"""

    def test_add_quote(self, client):
        with logged_in(client):
            response = client.post(
                url_for('quotes.add_quote'),
                data={
                    'text': 'He is not the Messiah!',
                    'who': 'Brians mother',
                },
                follow_redirects=True
            )
            text = response.get_data(as_text=True)

            assert response.status_code == 200
            assert 'Citat tillagt!' in text

            quote = models.Quote.query.one()
            assert quote.text == 'He is not the Messiah!'
            assert quote.who == 'Brians mother'

    def test_add_quote_requires_text(self, client):
        with logged_in(client):
            response = client.post(
                url_for('quotes.add_quote'),
                data={'text': '', 'who': 'Nobody'}
            )

            assert response.status_code == 200
            assert models.Quote.query.count() == 0

    def test_single_quote_page(self, client):
        quote = models.Quote(
            text="And now for something completely different.",
            who="Newsreader [John Cleese]"
        )
        models.db.session.add(quote)
        models.db.session.commit()

        with logged_in(client):
            response = client.get(url_for('quotes.quote', quote_id=quote.id))
            text = response.get_data(as_text=True)

            assert response.status_code == 200
            assert quote.text in text
            # The search box and date scrubber are only on the list.
            assert 'id="quote-filter"' not in text
            assert 'id="quote-scrubber"' not in text

    def test_unknown_quote_404(self, client):
        with logged_in(client):
            response = client.get(url_for('quotes.quote', quote_id=4711))
            assert response.status_code == 404
