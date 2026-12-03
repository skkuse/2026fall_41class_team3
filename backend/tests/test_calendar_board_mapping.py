"""고정 매핑의 ID·소속·URL을 제공 초기 데이터와 대조한다. 검증 중에도 DB 연결은 필요 없다."""
import json
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from calendar_processing.board_mapping import BOARD_MAPPING, list_boards


def test_fixed_mapping_matches_verified_reference_seed():
    path = Path(__file__).resolve().parents[1] / 'db/seed/prototype_reference.json'
    reference = json.loads(path.read_text(encoding='utf-8'))
    departments = {d['dept_id']: d for d in reference['departments']}
    expected = {}
    for board in reference['boards']:
        if not board['is_active']:
            continue
        dept = departments.get(board['dept_id'])
        if board['scope'] == 'DEPT' and dept and dept['is_selectable']:
            expected[board['board_id']] = ((dept['dept_id'],), dept['name'], board['name'], board['list_url'])
        elif board['name'] == '학부대학 공지':
            expected[board['board_id']] = (
                (1, 2, 3, 4, 5), '학부대학 소속 전체 계열(인문과학·사회과학·자연과학·공학·자유전공)',
                board['name'], board['list_url'])
    actual = {bid: (b.department_ids, b.department_name, b.board_name, b.list_url)
              for bid, b in BOARD_MAPPING.items()}
    assert actual == expected


def test_fixed_mapping_keeps_common_streams_and_excludes_other_common_boards():
    assert BOARD_MAPPING[58].department_ids == (50,)
    assert BOARD_MAPPING[60].department_ids == (73,)
    assert BOARD_MAPPING[3].department_ids == (1, 2, 3, 4, 5)
    assert {1, 2, 4, 54, 56, 59}.isdisjoint(BOARD_MAPPING)


def test_fixed_mapping_cannot_be_mutated_by_a_processing_batch():
    with pytest.raises(TypeError):
        BOARD_MAPPING[58] = BOARD_MAPPING[60]
    with pytest.raises(FrozenInstanceError):
        BOARD_MAPPING[58].department_name = '변경'
    rows = list_boards()
    row = next(row for row in rows if row['board_id'] == 58)
    row['department_ids'].append(999)
    assert BOARD_MAPPING[58].department_ids == (50,)
