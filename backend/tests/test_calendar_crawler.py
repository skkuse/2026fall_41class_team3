"""실제 사이트 구조를 닮은 최소 HTML로 수집 경계와 Worker 전달을 검증한다."""
import base64
import io
import json
from unittest.mock import Mock

import pytest
import requests

from calendar_processing import crawler
from calendar_processing.crawler_parsers import CrawlError, PostLink, parse_detail, parse_list


BASE = 'https://cse.skku.edu/cse/notice.do'
PNG = b'\x89PNG\r\n\x1a\nexample'


def cms_list(numbers, *, pinned=(), offset=None):
    rows = []
    for number in [*pinned, *numbers]:
        top = 'board-list-content-top' if number in pinned else ''
        label = '공지' if number in pinned else f'No.{number}'
        rows.append(f'<li><dl><dt class="board-list-content-title {top}">'
                    f'<a href="?mode=view&amp;articleNo={number}">[공지] 일정 {number}</a></dt>'
                    f'<dd class="board-list-content-info"><ul><li>{label}</li></ul></dd></dl></li>')
    next_link = f'<a href="?mode=list&amp;article.offset={offset}">다음</a>' if offset is not None else ''
    return '<ul class="board-list-wrap">' + ''.join(rows) + '</ul>' + next_link


def detail(images=()):
    return '<div class="board-view-title-wrap"><h4>원본 공지</h4></div><div class="board-view-content-wrap">' \
        '<p><span>12월 </span><span>1일</span> 학과 특강</p><p>신청 안내</p>' + \
        ''.join(f'<img src="{url}">' for url in images) + '</div>'


class FakeClient:
    def __init__(self):
        self.pages = {}
        self.calls = []
        self.closed = False

    def html(self, url):
        self.calls.append(url)
        if 'articleNo=' in url:
            return detail(), url
        if url in self.pages:
            value = self.pages[url]
            if isinstance(value, Exception):
                raise value
            return value, url
        return cms_list([]), url

    def image(self, url):
        return {'contentType': 'image/png', 'dataBase64': base64.b64encode(PNG).decode()}

    def close(self):
        self.closed = True


def test_cms_pinned_posts_are_excluded_without_confusing_title_prefix():
    page = parse_list(cms_list([10, 9], pinned=[99], offset=10), BASE)
    assert [(p.notice_id, p.pinned) for p in page.posts] == [('99', True), ('10', False), ('9', False)]
    assert page.posts[1].title == '[공지] 일정 10'  # 제목 문자열만 보고 고정 여부를 판단하지 않는다.
    assert 'article.offset=10' in page.next_url


@pytest.mark.parametrize('html,url,expected,pinned', [
    ('<form id="fboardlist"><li class="notice"><a href="?bo_table=N3&wr_id=9"><article class="bo_info"><h2>'
     '<span class="category notice">공지</span>장학 안내</h2></article></a></li></form>',
     'https://bio.skku.edu/bbs/board.php?bo_table=N3', '9', True),
    ('<table><tr><td><img src="/skin/btn_notice.gif"></td><td><a href="?tbl=bbs42&mode=VIEW&num=471">특강</a></td></tr></table>',
     'https://nano.skku.edu/bbs/board.php?tbl=bbs42', '471', True),
    ('<table class="board_table"><thead><a href="?sort=title">정렬</a></thead><tr><td>100</td>'
     '<td><a href="?hCode=BOARD&bo_idx=17&page=view&idx=7">특강</a></td></tr></table>',
     'https://cal.skku.edu/index.php?hCode=BOARD&bo_idx=17', '7', False),
    ('<div class="w-dyn-item"><a href="/post/lecture"><div class="table-line-copy"><div>50</div>'
     '<div class="text-block-8-copy">[중요] 특강</div></div></a></div>',
     'https://ott.skku.edu/ftm-skku-edu/notice', '50', False),
    ('<ul class="kboard-list"><tbody><tr><td>1</td><td><a href="?mod=document&uid=5">특강</a></td></tr></tbody></ul>',
     'https://cheme.skku.edu/notice-undergraduate/', '5', False),
    ('<ul class="noticeList"><li><h3 class="noticeTit"><a href="?mode=view&articleNo=77">특강</a></h3></li></ul>',
     'https://chem.skku.edu/chem/News/notice.do', '77', False),
])
def test_other_board_layouts(html, url, expected, pinned):
    post, = parse_list(html, url).posts
    assert post.notice_id == expected and post.pinned == pinned


def test_integrated_board_uses_displayed_number_instead_of_changing_token():
    template = '<ul class="board-list-wrap"><li><dt class="board-list-content-title">' \
               '<a href="?mode=view&itemId={token}&viewBoardId=138880">특강</a></dt>' \
               '<div class="board-list-content-info"><li>No.414</li></div></li></ul>'
    a = parse_list(template.format(token='old-token'), BASE).posts[0]
    b = parse_list(template.format(token='new-token'), BASE).posts[0]
    assert a.notice_id == b.notice_id == '414'


def test_detail_preserves_text_and_image_order_without_menu_or_scripts():
    html = '<nav>메뉴<img src="logo.png"></nav>' + detail(['first.png', '/second.jpg', 'first.png'])
    html = html.replace('</div>', '<script>private()</script></div>', 1)
    title, body, images = parse_detail(html, BASE, PostLink('1', '목록', BASE, False))
    assert title == '원본 공지' and '12월 1일' in body and '\n신청 안내' in body
    assert 'private' not in body and '메뉴' not in body
    assert images == ['https://cse.skku.edu/cse/first.png', 'https://cse.skku.edu/second.jpg']


@pytest.mark.parametrize('selector', ['id="bo_v_con"', 'id="DivContents"', 'class="board_content"',
                                            'class="rich-text-block-3 w-richtext"', 'class="entry-content"',
                                            'class="noticeViewCont"'])
def test_detail_body_layouts(selector):
    _, content, _ = parse_detail(f'<div {selector}>본문 내용</div>', BASE, PostLink('1', '제목', BASE, False))
    assert content == '본문 내용'


@pytest.mark.parametrize('html', ['<html>로그인하세요</html>', '<div class="board-view-content-wrap"><img src="a.png"></div>'])
def test_missing_or_image_only_body_is_not_invented(html):
    with pytest.raises(CrawlError):
        parse_detail(html, BASE, PostLink('1', '제목', BASE, False))


def test_crawl_collects_30_regular_posts_across_pages_and_deduplicates_pins():
    client = FakeClient()
    first = crawler.first_list_url(BASE)
    second = BASE + '?mode=list&article.offset=10'
    third = BASE + '?mode=list&article.offset=20'
    client.pages = {first: cms_list(range(30, 20, -1), pinned=[99], offset=10),
                    second: cms_list(range(20, 10, -1), pinned=[99], offset=20),
                    third: cms_list(range(10, 0, -1), pinned=[99])}
    output = io.StringIO()
    report = crawler.crawl_board(58, client, output)
    posts = [json.loads(line) for line in output.getvalue().splitlines()]
    assert [row['noticeId'] for row in posts] == [str(i) for i in range(30, 0, -1)]
    assert report['pagesFetched'] == 3 and report['skippedPinnedCount'] == 1
    assert report['writtenCount'] == report['selectedCount'] == 30
    assert report['status'] == 'COMPLETED'
    assert all(row['boardId'] == 58 for row in posts)


def test_detail_failure_does_not_backfill_with_older_than_latest_30():
    client = FakeClient()
    client.pages[crawler.first_list_url(BASE)] = cms_list(range(31, 0, -1))
    original = client.html
    def fail_one(url):
        if url.endswith('articleNo=30'):
            raise CrawlError('HTTP_503')
        return original(url)
    client.html = fail_one
    output = io.StringIO()
    report = crawler.crawl_board(58, client, output)
    assert report['selectedCount'] == 30 and report['writtenCount'] == 29 and report['status'] == 'PARTIAL'
    assert 'articleNo=1' not in client.calls  # 목록 마지막의 31번째 일반 글로 대체하지 않는다.


def test_first_image_failure_keeps_position_for_worker():
    client = FakeClient()
    client.pages[crawler.first_list_url(BASE)] = cms_list([10])
    original = client.html
    client.html = lambda url: (detail(['first.png', 'second.png']), url) if 'articleNo=' in url else original(url)
    original_image = client.image
    def image(url):
        if 'first.png' in url:
            raise CrawlError('HTTP_404')
        return original_image(url)
    client.image = image
    output = io.StringIO()
    report = crawler.crawl_board(58, client, output)
    record = json.loads(output.getvalue())
    assert record['images'][0] == {'contentType': '', 'dataBase64': ''}
    assert record['images'][1]['contentType'] == 'image/png'
    assert report['errors'][0]['stage'] == 'IMAGE'


def test_stalled_pagination_is_reported():
    client = FakeClient()
    client.pages[crawler.first_list_url(BASE)] = cms_list([10], offset=10)
    client.pages[BASE + '?mode=list&article.offset=10'] = cms_list([10], offset=20)
    report = crawler.crawl_board(58, client, io.StringIO())
    assert report['status'] == 'PARTIAL' and report['errors'][0]['code'] == 'PAGINATION_STALLED'


def test_http_failures_redirects_and_decoding(monkeypatch):
    client = crawler.HttpClient(delay=0)
    response = Mock(status_code=200, content='한글 본문'.encode('utf-8'), encoding='ISO-8859-1', url=BASE)
    monkeypatch.setattr(client.session, 'get', Mock(return_value=response))
    assert client.html(BASE)[0] == '한글 본문'
    response.status_code = 503
    with pytest.raises(CrawlError, match='HTTP_503'):
        client.html(BASE)
    client.session.get.side_effect = requests.Timeout()
    with pytest.raises(CrawlError, match='REQUEST_TIMEOUT'):
        client.html(BASE)
    client.close()


def test_image_data_uri_and_untrusted_redirect_are_not_fetched(monkeypatch):
    client = crawler.HttpClient(delay=0)
    get = Mock()
    monkeypatch.setattr(client.session, 'get', get)
    image = client.image('data:image/png;base64,' + base64.b64encode(PNG).decode())
    assert image['contentType'] == 'image/png'
    get.assert_not_called()
    get.return_value = Mock(status_code=302, headers={'Location': 'http://127.0.0.1/private'})
    with pytest.raises(CrawlError, match='UNSUPPORTED_URL_HOST'):
        client.html(BASE)
    assert get.call_count == 1
    client.close()


@pytest.mark.parametrize('data,encoding,expected', [
    ('한글 본문'.encode('cp949'), 'ISO-8859-1', '한글 본문'),
    ('한글'.encode('utf-8') + b'\xff' + ' 본문'.encode('utf-8'), 'UTF-8', '한글\ufffd 본문'),
])
def test_declared_utf8_with_bad_bytes_and_legacy_korean_encoding(monkeypatch, data, encoding, expected):
    client = crawler.HttpClient(delay=0)
    response = Mock(status_code=200, content=data, encoding=encoding, url=BASE)
    monkeypatch.setattr(client.session, 'get', Mock(return_value=response))
    try:
        assert client.html(BASE)[0] == expected
    finally:
        client.close()


def test_cal_pinned_rows_and_pg_pagination_do_not_confuse_sort_headers():
    url = 'https://cal.skku.edu/index.php?hCode=BOARD&bo_idx=17&page=list&pg=1'
    html = '<table class="board_table"><tr><th><a href="?sort=title">제목</a></th></tr>' \
           '<tr><td><span class="label-warning">공지</span></td>' \
           '<td><a href="?page=view&idx=7">고정 글</a></td></tr>' \
           '<tr><td>6</td><td><a href="?page=view&idx=6">[공지] 일반 글</a></td></tr></table>' \
           '<a href="?page=list&pg=10">끝</a><a href="?page=list&pg=2">다음</a>'
    page = parse_list(html, url)
    assert [(p.notice_id, p.pinned) for p in page.posts] == [('7', True), ('6', False)]
    assert page.next_url.endswith('page=list&pg=2')


def test_cli_writes_worker_input_and_reports_failed_board_without_stopping(tmp_path, monkeypatch, capsys):
    client = FakeClient()
    client.pages[crawler.first_list_url(BASE)] = cms_list([1])
    other = crawler.first_list_url(crawler.BOARD_MAPPING[60].list_url)
    client.pages[other] = CrawlError('HTTP_403')
    monkeypatch.setattr(crawler, 'HttpClient', lambda **kwargs: client)
    path = tmp_path / 'posts.jsonl'
    assert crawler.main(['--board-id', '60', '58', '--output', str(path)]) == 1
    from calendar_processing.contracts import read_notice
    notice = read_notice(path.read_text(encoding='utf-8'))
    assert notice.board_id == 58 and notice.notice_id == '1'
    report = json.loads(path.with_suffix('.report.json').read_text(encoding='utf-8'))
    assert [r['status'] for r in report['boards']] == ['FAILED', 'COMPLETED']
    assert report['excludePinned'] is True and report['limitPerBoard'] == 30
    assert client.closed
    assert json.loads(capsys.readouterr().out)['writtenCount'] == 1


def test_cli_does_not_overwrite_existing_files(tmp_path):
    path = tmp_path / 'posts.jsonl'
    path.write_text('existing', encoding='utf-8')
    with pytest.raises(SystemExit):
        crawler.main(['--output', str(path)])
    assert path.read_text(encoding='utf-8') == 'existing'


def test_crawl_file_can_be_processed_and_read_through_calendar_api(tmp_path, monkeypatch):
    from flask import Flask
    from api.calendar import bp
    from calendar_processing import worker
    from db.engine import configure, init_db, make_engine
    from db.seed_data import load_reference
    from tests.test_calendar_processing import candidate, checked, extracted

    client = FakeClient()
    client.pages[crawler.first_list_url(BASE)] = cms_list([123])
    output = tmp_path / 'posts.jsonl'
    with output.open('w', encoding='utf-8') as stream:
        crawler.crawl_board(58, client, stream)
    path = tmp_path / 'test.db'
    engine = make_engine(str(path))
    init_db(engine)
    configure(engine)
    load_reference()
    agent = Mock()
    agent.extract.return_value = extracted(candidate())
    agent.verify.return_value = {'results': [checked()]}
    monkeypatch.setattr(worker, 'OpenAIAgent', lambda **kwargs: agent)
    try:
        assert worker.main(['--input', str(output), '--db-path', str(path), '--image-dir', str(tmp_path/'images')]) == 0
        assert agent.extract.call_args.args[0]['departmentName'] == '소프트웨어학과'
        app = Flask(__name__)
        app.register_blueprint(bp)
        event, = app.test_client().get('/api/departments/50/events?month=2026-12').json['events']
        assert event['noticeTitle'] == '원본 공지'
    finally:
        engine.dispose()
