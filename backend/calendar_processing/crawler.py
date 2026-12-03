"""공개 게시판을 수동 수집하여 Worker 입력 JSONL을 만든다. DB·GPT는 호출하지 않는다."""
import argparse
import base64
import json
import math
import sys
import time
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests

from .board_mapping import BOARD_MAPPING
from .crawler_parsers import CrawlError, first_list_url, parse_detail, parse_list, query_url


class HttpClient:
    def __init__(self, *, timeout=15.0, delay=0.3):
        self.session = requests.Session()
        self.session.headers['User-Agent'] = (
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
            'Chrome/131.0 Safari/537.36 SKKUMateManualCrawler/1.0')
        self.timeout, self.delay, self.last_request = timeout, delay, None

    def _get(self, url: str, *, image=False):
        for _ in range(6):
            parts = urlsplit(url)
            host = parts.hostname or ''
            school = host == 'skku.edu' or host.endswith('.skku.edu')
            cdn = host in {'cdn.prod.website-files.com', 'uploads-ssl.webflow.com'}
            if parts.scheme not in {'http', 'https'} or parts.username or parts.password or not (school or image and cdn):
                raise CrawlError('UNSUPPORTED_URL_HOST')
            if self.last_request is not None:
                time.sleep(max(0, self.delay - (time.monotonic() - self.last_request)))
            self.last_request = time.monotonic()
            try:
                response = self.session.get(url, timeout=self.timeout, allow_redirects=False)
            except requests.Timeout:
                raise CrawlError('REQUEST_TIMEOUT') from None
            except requests.RequestException:
                raise CrawlError('REQUEST_FAILED') from None
            if response.status_code in {301, 302, 303, 307, 308}:
                location = response.headers.get('Location')
                response.close()
                if not location:
                    raise CrawlError('INVALID_REDIRECT')
                url = urljoin(url, location)
                continue
            if response.status_code != 200:
                code = response.status_code
                response.close()
                raise CrawlError(f'HTTP_{code}')
            return response
        raise CrawlError('TOO_MANY_REDIRECTS')

    def html(self, url: str) -> tuple[str, str]:
        response = self._get(url)
        try:
            data = response.content
            for encoding in ('utf-8-sig', 'cp949'):
                try:
                    return data.decode(encoding), response.url
                except UnicodeError:
                    # 일부 학교 페이지는 UTF-8 문서에 잘못된 단일 바이트가 섞여 있다.
                    # 헤더가 UTF-8이면 잘못된 글자만 대체해 나머지 한글을 보존한다.
                    if encoding == 'utf-8-sig' and (response.encoding or '').lower().replace('-', '') in {'utf8', 'utf8sig'}:
                        return data.decode('utf-8-sig', errors='replace'), response.url
            raise CrawlError('UNSUPPORTED_ENCODING')
        finally:
            response.close()

    def image(self, url: str) -> dict:
        if url.startswith('data:'):
            header, separator, encoded = url.partition(',')
            if not separator or ';base64' not in header:
                raise CrawlError('INVALID_IMAGE_DATA')
            try:
                data = base64.b64decode(encoded, validate=True)
            except ValueError:
                raise CrawlError('INVALID_IMAGE_DATA') from None
        else:
            response = self._get(url, image=True)
            try:
                data = response.content
            finally:
                response.close()
        if data.startswith(b'\x89PNG\r\n\x1a\n'):
            mime = 'image/png'
        elif data.startswith(b'\xff\xd8\xff'):
            mime = 'image/jpeg'
        elif data.startswith((b'GIF87a', b'GIF89a')):
            mime = 'image/gif'
        elif data.startswith(b'RIFF') and data[8:12] == b'WEBP':
            mime = 'image/webp'
        else:
            raise CrawlError('UNSUPPORTED_IMAGE_CONTENT')
        return {'contentType': mime, 'dataBase64': base64.b64encode(data).decode('ascii')}

    def close(self):
        self.session.close()


def crawl_board(board_id: int, client: HttpClient, output, *, limit=30, max_pages=100) -> dict:
    board = BOARD_MAPPING[board_id]
    result = {'boardId': board_id, 'boardName': board.board_name, 'listUrl': board.list_url,
              'status': 'COMPLETED', 'selectedCount': 0, 'writtenCount': 0, 'skippedPinnedCount': 0,
              'pagesFetched': 0, 'exhausted': False, 'errors': []}
    page_url, pages, seen = first_list_url(board.list_url), set(), set()
    while page_url and result['selectedCount'] < limit:
        if page_url in pages or result['pagesFetched'] >= max_pages:
            result['errors'].append({'stage': 'LIST', 'code': 'PAGINATION_LIMIT_OR_LOOP'})
            break
        pages.add(page_url)
        try:
            html, fetched_url = client.html(page_url)
            page = parse_list(html, fetched_url)
        except CrawlError as error:
            result['errors'].append({'stage': 'LIST', 'code': str(error)})
            break
        result['pagesFetched'] += 1
        fresh = 0
        for post in page.posts:
            if post.notice_id in seen:
                continue
            seen.add(post.notice_id)
            fresh += 1
            if post.pinned:
                result['skippedPinnedCount'] += 1
                continue
            result['selectedCount'] += 1
            try:
                detail, detail_url = client.html(post.url)
                title, content, image_urls = parse_detail(detail, detail_url, post)
            except CrawlError as error:
                result['errors'].append({'stage': 'DETAIL', 'noticeId': post.notice_id, 'code': str(error)})
            else:
                images = []
                for image_url in image_urls:
                    try:
                        images.append(client.image(image_url))
                    except CrawlError as error:
                        # 첫 이미지 실패가 다음 이미지를 대표 이미지로 승격시키지 않도록 순서를 유지한다.
                        images.append({'contentType': '', 'dataBase64': ''})
                        result['errors'].append({'stage': 'IMAGE', 'noticeId': post.notice_id,
                                                 'imageIndex': len(images) - 1, 'code': str(error)})
                source_url = query_url(detail_url, **{'article.offset': None, 'articleLimit': None})
                output.write(json.dumps({'boardId': board_id, 'noticeId': post.notice_id, 'title': title,
                                         'content': content, 'sourceUrl': source_url, 'images': images},
                                        ensure_ascii=False) + '\n')
                output.flush()
                result['writtenCount'] += 1
            if result['selectedCount'] >= limit:
                break
        if result['selectedCount'] >= limit:
            break
        if page.next_url and not fresh:
            result['errors'].append({'stage': 'LIST', 'code': 'PAGINATION_STALLED'})
            break
        page_url = page.next_url
        if page_url is None:
            result['exhausted'] = True
    if result['errors']:
        result['status'] = 'PARTIAL' if result['writtenCount'] else 'FAILED'
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='고정 공지를 제외한 최근 일반 게시글을 JSONL로 수집')
    parser.add_argument('--output', required=True, help='저장할 UTF-8 JSONL 파일')
    parser.add_argument('--report', help='수집 결과 보고서 JSON (기본: 출력 파일명.report.json)')
    parser.add_argument('--board-id', type=int, nargs='+', help='수집할 게시판 ID. 생략하면 코드에 등록된 전체 게시판')
    parser.add_argument('--limit', type=int, default=30, help='게시판별 일반 게시글 수 (1~30, 기본 30)')
    parser.add_argument('--max-pages', type=int, default=100, help='게시판별 최대 목록 페이지 수')
    parser.add_argument('--timeout', type=float, default=15.0)
    parser.add_argument('--delay', type=float, default=0.3, help='HTTP 요청 사이 최소 간격(초)')
    args = parser.parse_args(argv)
    ids = list(dict.fromkeys(args.board_id if args.board_id is not None else BOARD_MAPPING))
    if any(bid not in BOARD_MAPPING for bid in ids):
        parser.error('--board-id에 코드 매핑에 없는 ID가 있습니다.')
    if not 1 <= args.limit <= 30 or args.max_pages < 1:
        parser.error('--limit은 1~30, --max-pages는 양수여야 합니다.')
    if not math.isfinite(args.timeout) or args.timeout <= 0 or not math.isfinite(args.delay) or args.delay < 0:
        parser.error('--timeout은 양수, --delay는 0 이상인 유한한 값이어야 합니다.')
    path = Path(args.output).expanduser().resolve()
    report_path = Path(args.report).expanduser().resolve() if args.report else path.with_suffix('.report.json')
    if path == report_path:
        parser.error('출력과 보고서는 서로 다른 파일이어야 합니다.')
    if path.exists() or report_path.exists():
        parser.error('기존 출력·보고서 파일은 덮어쓰지 않습니다. 새 파일명을 지정해 주세요.')
    results, interrupted, client = [], False, HttpClient(timeout=args.timeout, delay=args.delay)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('x', encoding='utf-8', newline='\n') as output:
            for board_id in ids:
                result = crawl_board(board_id, client, output, limit=args.limit, max_pages=args.max_pages)
                results.append(result)
                print(json.dumps(result, ensure_ascii=False), file=sys.stderr, flush=True)
    except KeyboardInterrupt:
        interrupted = True
    except OSError:
        print(json.dumps({'status': 'FAILED', 'code': 'OUTPUT_WRITE_FAILED'}), file=sys.stderr)
        return 1
    finally:
        client.close()
    report = {'requestedBoards': ids, 'limitPerBoard': args.limit, 'excludePinned': True,
              'interrupted': interrupted, 'boards': results}
    try:
        with report_path.open('x', encoding='utf-8') as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
    except OSError:
        print(json.dumps({'status': 'FAILED', 'code': 'REPORT_WRITE_FAILED'}), file=sys.stderr)
        return 1
    print(json.dumps({'output': str(path), 'report': str(report_path), 'boardsProcessed': len(results),
                      'writtenCount': sum(row['writtenCount'] for row in results)}, ensure_ascii=False))
    return 130 if interrupted else int(any(row['status'] != 'COMPLETED' for row in results))


if __name__ == '__main__':
    raise SystemExit(main())
