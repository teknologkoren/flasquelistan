#!/usr/bin/env python3
"""Report User.active / Group.active mismatches without modifying the database.

Usage: python3 check_active_membership.py /path/to/live/db.sqlite
Use the SQLite file configured by SQLALCHEMY_DATABASE_URI in instance/config.py.
Requires only Python's standard library; the app is not imported or started.
Exit codes: 0 = consistent, 1 = mismatches found, 2 = error.
"""

import argparse
from contextlib import closing
import csv
from pathlib import Path
import sqlite3
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path, help='Path to the live SQLite database')
    args = parser.parse_args()

    try:
        # mode=ro also prevents accidentally creating a database at a mistyped path.
        uri = args.database.resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            rows = connection.execute('''
                SELECT u.id, u.first_name, u.last_name, u.active,
                       u.group_id, g.name, g.active
                FROM "user" AS u
                LEFT JOIN "group" AS g ON g.id = u.group_id
                ORDER BY u.id
            ''').fetchall()
    except (OSError, sqlite3.Error) as error:
        print(f'Error: {error}', file=sys.stderr)
        return 2

    mismatches = [row for row in rows if row[3] != bool(row[6])]
    print(f'Checked {len(rows)} users; {len(mismatches)} active-status mismatches.')
    print('Expected active = group.active; no group means inactive.')
    if mismatches:
        writer = csv.writer(sys.stdout, delimiter='\t', lineterminator='\n')
        writer.writerow(['user_id', 'name', 'user_active', 'group_id', 'group',
                         'group_active', 'expected_active'])
        for user_id, first, last, active, group_id, group, group_active in mismatches:
            group_label = group if group is not None else (
                '(no group)' if group_id is None else '(missing group)'
            )
            writer.writerow([user_id, ' '.join(filter(None, [first, last])),
                             active, group_id, group_label, group_active,
                             int(bool(group_active))])
    return 1 if mismatches else 0


if __name__ == '__main__':
    sys.exit(main())
