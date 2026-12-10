"""Import the accompanying calendar-only bundle. Python standard library only.

Run --check first. No .env loading, network requests, or Agent calls.
"""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import sys
import uuid


COLUMNS = (
    'notice_title', 'event_title', 'description', 'start_at', 'end_at',
    'all_day', 'place', 'target_audience', 'organizer', 'kind', 'source_url',
    'image_path', 'board_id', 'notice_id', 'is_active',
)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def image_file(root, relative):
    parts = PurePosixPath(relative)
    if ('\\' in relative or ':' in relative or parts.is_absolute()
            or len(parts.parts) != 2 or parts.parts[0] != 'events'
            or any(part in ('.', '..') for part in parts.parts)):
        raise ValueError('Invalid image path: ' + relative)
    root = root.resolve()
    path = root.joinpath(*parts.parts)
    if not path.resolve().is_relative_to(root):
        raise ValueError('Image path escapes image directory')
    return path


def load_bundle(bundle):
    manifest = json.loads((bundle / 'manifest.json').read_text(encoding='utf-8'))
    data_path = bundle / 'calendar.json'
    if manifest['formatVersion'] != 1 or digest(data_path) != manifest['dataSha256']:
        raise ValueError('Unsupported or damaged calendar bundle')
    data = json.loads(data_path.read_text(encoding='utf-8'))
    if set(data) != {'schedules', 'scheduleDepartments', 'references'}:
        raise ValueError('Unexpected calendar data sections')
    ids = set()
    for row in data['schedules']:
        if set(row) != set(COLUMNS) | {'schedule_id'}:
            raise ValueError('Unexpected schedule columns')
        sid = row['schedule_id']
        if type(sid) is not int or sid <= 0 or sid in ids:
            raise ValueError('Invalid or duplicate schedule ID')
        if type(row['board_id']) is not int or not row['notice_id']:
            raise ValueError('A schedule needs board_id and notice_id')
        ids.add(sid)
    links = defaultdict(set)
    for row in data['scheduleDepartments']:
        if set(row) != {'schedule_id', 'dept_id'} or row['schedule_id'] not in ids:
            raise ValueError('Invalid department link')
        if type(row['dept_id']) is not int or row['dept_id'] in links[row['schedule_id']]:
            raise ValueError('Invalid or duplicate department link')
        links[row['schedule_id']].add(row['dept_id'])
    if set(links) != ids:
        raise ValueError('Every schedule must have a department link')
    paths = {r['image_path'] for r in data['schedules'] if r['image_path']}
    if paths != set(manifest['images']):
        raise ValueError('Image manifest does not match schedules')
    for relative, expected in manifest['images'].items():
        path = image_file(bundle / 'images', relative)
        if not path.is_file() or digest(path) != expected:
            raise ValueError('Missing or damaged image: ' + relative)
    counts = {'schedules': len(ids), 'departmentLinks': len(data['scheduleDepartments']),
              'images': len(paths)}
    if manifest['counts'] != counts:
        raise ValueError('Bundle counts do not match manifest')
    return data, links, manifest


def check_references(conn, data):
    required = set(COLUMNS) | {'schedule_id'}
    if not required.issubset({r[1] for r in conn.execute('PRAGMA table_info(schedule)')}):
        raise ValueError('Target DB needs the current calendar schema; initialize it first')
    for table in ('schedule_department', 'department', 'faculty', 'board'):
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            raise ValueError('Missing target table: ' + table)
    refs = data['references']
    if set(refs) != {'departments', 'boards'}:
        raise ValueError('Invalid reference metadata')
    departments = {r['dept_id']: r for r in refs['departments']}
    boards = {r['board_id']: r for r in refs['boards']}
    needed_depts = {r['dept_id'] for r in data['scheduleDepartments']}
    needed_boards = {r['board_id'] for r in data['schedules']}
    if set(departments) != needed_depts or set(boards) != needed_boards:
        raise ValueError('Incomplete reference metadata')
    for dept in departments.values():
        row = conn.execute('SELECT d.dept_id,d.name,d.campus,f.name AS faculty_name '
                           'FROM department d JOIN faculty f ON f.faculty_id=d.faculty_id '
                           'WHERE d.dept_id=?', (dept['dept_id'],)).fetchone()
        if row is None or dict(row) != dept:
            raise ValueError('Department ID/name/faculty mismatch: ' + str(dept['dept_id']))
    for board in boards.values():
        row = conn.execute('SELECT board_id,name,scope,dept_id,faculty_id,list_url '
                           'FROM board WHERE board_id=?', (board['board_id'],)).fetchone()
        if row is None or dict(row) != board:
            raise ValueError('Board ID/mapping/URL mismatch: ' + str(board['board_id']))


def transfer(bundle, database, image_dir, check=False):
    bundle, database, image_dir = map(lambda p: Path(p).resolve(), (bundle, database, image_dir))
    if not database.is_file():
        raise ValueError('Target DB does not exist; initialize DB and seed reference data first')
    if database.is_relative_to(bundle) or image_dir.is_relative_to(bundle):
        raise ValueError('Target DB and image directory must be outside the shared bundle')
    data, links, manifest = load_bundle(bundle)
    conn = sqlite3.connect(database.as_uri() + ('?mode=ro' if check else '?mode=rw'), uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    created = []
    backup = None
    committed = False
    try:
        conn.execute('PRAGMA foreign_keys=ON')
        check_references(conn, data)
        if conn.execute('PRAGMA foreign_key_check').fetchone() is not None:
            raise ValueError('Target DB already has foreign-key violations')
        if not check:
            stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
            backup = database.with_name(database.name + '.before-calendar-' + stamp + '-' + uuid.uuid4().hex[:8] + '.bak')
            with sqlite3.connect(backup) as target:
                conn.backup(target)
        conn.execute('BEGIN' if check else 'BEGIN IMMEDIATE')
        check_references(conn, data)
        groups = defaultdict(list)
        for row in data['schedules']:
            groups[(row['board_id'], row['notice_id'])].append(row)
        pending = []
        skipped_notices = 0
        for (board, notice), rows in groups.items():
            if conn.execute('SELECT 1 FROM schedule WHERE board_id=? AND notice_id=? LIMIT 1', (board, notice)).fetchone():
                skipped_notices += 1
            else:
                pending.extend(rows)
        image_paths = {r['image_path'] for r in pending if r['image_path']}
        for relative in sorted(image_paths):
            dest = image_file(image_dir, relative)
            if dest.exists() and (not dest.is_file() or digest(dest) != manifest['images'][relative]):
                raise ValueError('Existing image has different contents: ' + relative)
        if not check:
            for relative in sorted(image_paths):
                dest = image_file(image_dir, relative)
                dest.parent.mkdir(parents=True, exist_ok=True)
                try:
                    stream = dest.open('xb')
                except FileExistsError:
                    if not dest.is_file() or digest(dest) != manifest['images'][relative]:
                        raise ValueError('Image collision: ' + relative)
                    continue
                created.append(dest)
                with stream, image_file(bundle / 'images', relative).open('rb') as source:
                    shutil.copyfileobj(source, stream)
            for row in pending:
                cur = conn.execute('INSERT INTO schedule (' + ','.join(COLUMNS) + ') VALUES ('
                                   + ','.join('?' for _ in COLUMNS) + ')', [row[k] for k in COLUMNS])
                conn.executemany('INSERT INTO schedule_department(schedule_id,dept_id) VALUES (?,?)',
                                 [(cur.lastrowid, dept) for dept in sorted(links[row['schedule_id']])])
            if conn.execute('PRAGMA foreign_key_check').fetchone() is not None:
                raise ValueError('Import would create foreign-key violations')
            conn.commit()
            committed = True
        else:
            conn.rollback()
        return {'mode': 'check' if check else 'import', 'bundleSchedules': len(data['schedules']),
                'wouldImport' if check else 'imported': len(pending),
                'departmentLinks': sum(len(links[r['schedule_id']]) for r in pending),
                'skippedNotices': skipped_notices,
                'skippedSchedules': len(data['schedules']) - len(pending),
                'copiedImages': len(created), 'backup': str(backup) if backup else None}
    finally:
        if not committed:
            conn.rollback()
            for path in reversed(created):
                path.unlink(missing_ok=True)
        conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', required=True, help='Existing target app.db')
    parser.add_argument('--image-dir', required=True, help='Target CALENDAR_IMAGE_DIR')
    parser.add_argument('--bundle', default=str(Path(__file__).resolve().parent))
    parser.add_argument('--check', action='store_true', help='Validate only; do not create backups, files or DB rows')
    args = parser.parse_args()
    try:
        result = transfer(args.bundle, args.db, args.image_dir, args.check)
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
        print('ERROR: ' + str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
