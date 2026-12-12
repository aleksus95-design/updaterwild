"""Run the workflow's Python step against an in-memory GitHub API."""

import base64
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import textwrap
import time
import unittest
from unittest.mock import patch
import urllib.error
import urllib.parse
import urllib.request


WORKFLOW = Path(__file__).resolve().parents[1] / '.github/workflows/private-links.yml'
step = WORKFLOW.read_text(encoding='utf-8').split('        shell: python\n        run: |\n')[1]
workflow = {'__name__': 'workflow_test'}
NOW = 1_800_000_000
PUBLIC = 'aleksus95-design/updaterwild'
INDEX = '/repos/' + PUBLIC + '/contents/private_links.json'
ENV = {'PUBLIC_REPO': PUBLIC, 'PRIVATE_READ_TOKEN': 'test-read', 'PUBLIC_WRITE_TOKEN': 'test-write'}
TAG = 'client-20261121'
LIMIT = 10 * 1024**2
BUNDLE = 'MIDWAY-small-mods.zip'
MARKER = 'private-query-fixture'


def block_network(stack):
    stack.enter_context(patch.object(socket, 'getaddrinfo', side_effect=AssertionError('No network')))
    for method in ('connect', 'connect_ex', 'sendto'):
        stack.enter_context(patch.object(socket.socket, method, side_effect=AssertionError('No network')))


with contextlib.ExitStack() as stack:
    block_network(stack)
    stack.enter_context(patch.dict(os.environ, {}, clear=True))
    exec(compile(textwrap.dedent(step), str(WORKFLOW), 'exec'), workflow)


def encode(obj):
    return base64.b64encode(json.dumps(obj, separators=(',', ':')).encode()).decode()


def http_error(status, headers=None, body=None):
    return urllib.error.HTTPError('https://fixture.invalid/' + MARKER, status, MARKER, headers or {}, body)


def signed_url(lifetime=7200):
    token = encode({'exp': NOW + lifetime})
    query = urllib.parse.urlencode({'se': '2030-01-01T00:00:00Z', 'jwt': 'x.' + token + '.x'})
    return 'https://release-assets.githubusercontent.com/' + MARKER + '?' + query


def asset(profile, name, i, size):
    download = f'https://github.com/aleksus95-design/{profile}/releases/download/{TAG}/'
    return {'name': name, 'size': size, 'id': i, 'state': 'uploaded', 'digest': f'sha256:{i:064x}',
            'browser_download_url': download + urllib.parse.quote(name, safe='')}


class Response(io.BytesIO):
    status = 200


class BinaryResponse(Response):
    def read(self, *args):
        raise AssertionError('The binary asset body was read')


class ErrorBody(io.BytesIO):
    def read(self, size=-1):
        data = super().read(size)
        if self.tell() > 8192:
            raise AssertionError('More than 8192 error body bytes were read')
        return data


class GitHub:
    def __init__(self):
        self.rows = {profile: [asset(profile, n, i, LIMIT if n in workflow['REQUIRED_LINKS'] else LIMIT - 1)
                               for i, n in enumerate(sorted(workflow['REQUIRED_FILES']), 1)]
                     for profile in ('PvP', 'PvE')}
        self.index = None
        self.blob_sha = 'previous-blob'
        self.puts = []
        self.put_attempts = []
        self.requests = []
        self.delays = []
        self.faults = {}
        self.redirect = signed_url()
        self.after_write = None
        self.direct = {}
        self.public_direct = None
        self.public_requests = []
        self.metadata_requests = []
        self.metadata_changes = {}
        self.now = NOW

    def build_opener(self, *handlers):
        for handler in handlers:
            if isinstance(handler, type):
                handler = handler()
            if isinstance(handler, urllib.request.HTTPRedirectHandler) and handler.redirect_request(
                    None, None, 302, 'Found', {}, self.redirect) is None:
                return self
        raise AssertionError('Expected an opener that suppresses redirects')

    def open(self, request, timeout):
        parts = urllib.parse.urlsplit(request.full_url)
        if not 0 < timeout <= 30:
            raise AssertionError('Unexpected request timeout')
        if parts.hostname == 'github.com':
            self.public_requests.append(request.full_url)
            self.requests.append((request.get_method(), parts.path))
            if (request.get_method() != 'GET' or request.data is not None
                    or request.get_header('Range') != 'bytes=0-0'):
                raise AssertionError('Expected a ranged download GET')
            headers = {k.lower(): v for k, v in request.header_items()}
            if ({'authorization', 'cookie', 'proxy-authorization'} & headers.keys()
                    or any(token in request.full_url or any(token in v for v in headers.values())
                           for token in (ENV['PRIVATE_READ_TOKEN'], ENV['PUBLIC_WRITE_TOKEN']))):
                raise AssertionError('Credentials sent to the public download endpoint')
            if self.public_direct is not None:
                return self.public_direct
            raise http_error(302, {'Location': self.redirect})
        if parts.hostname != 'api.github.com':
            raise AssertionError('Unexpected outbound host')
        path = parts.path
        method = request.get_method()
        key = (method, path)
        self.requests.append(key)
        if key == ('PUT', INDEX):
            self.put_attempts.append(request.data)
        if self.faults.get(key):
            raise self.faults[key].pop(0)
        if path == INDEX:
            if request.get_header('Authorization') != 'Bearer test-write':
                raise AssertionError('Incorrect index credential')
            if method == 'PUT':
                self.puts.append(json.loads(request.data))
                self.index = json.loads(base64.b64decode(self.puts[-1]['content']))
                if self.after_write:
                    raise self.after_write
                return Response()
            if self.index is None:
                raise http_error(404)
            return Response(json.dumps({'sha': self.blob_sha, 'content': encode(self.index)}).encode())
        if method != 'GET' or request.get_header('Authorization') != 'Bearer test-read':
            raise AssertionError('Unexpected release request')
        for profile, rows in self.rows.items():
            root = '/repos/aleksus95-design/' + profile + '/releases/'
            if path == root + 'tags/' + TAG:
                return Response(b'{"id":123}')
            if path == root + '123/assets':
                params = urllib.parse.parse_qs(parts.query)
                if params['per_page'] != ['100']:
                    raise AssertionError('Unexpected page size')
                start = (int(params['page'][0]) - 1) * 100
                return Response(json.dumps(rows[start:start + 100]).encode())
            if path.startswith(root + 'assets/'):
                if request.get_header('Accept') == 'application/vnd.github+json':
                    self.metadata_requests.append(path)
                    row = next(r for r in rows if path == root + 'assets/' + str(r['id']))
                    return Response(json.dumps({**row, **self.metadata_changes}).encode())
                if request.get_header('Accept') != 'application/octet-stream':
                    raise AssertionError('Expected asset request')
                if path in self.direct:
                    return self.direct[path]
                raise http_error(302, {'Location': self.redirect})
        raise AssertionError('Unexpected outbound request')

    def run(self, sleep=None):
        buffer = io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, ENV, clear=True))
            stack.enter_context(patch.object(urllib.request, 'build_opener', side_effect=self.build_opener))
            block_network(stack)
            stack.enter_context(patch.object(time, 'sleep', side_effect=sleep or self.delays.append))
            stack.enter_context(patch.object(time, 'time', side_effect=lambda: self.now))
            stack.enter_context(contextlib.redirect_stdout(buffer))
            workflow['refresh']()
        return buffer.getvalue()


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.api = GitHub()
        self.release = ('GET', '/repos/aleksus95-design/PvP/releases/tags/' + TAG)

    def rejected(self, message='.'):
        with self.assertRaisesRegex(RuntimeError, message) as caught:
            self.api.run()
        self.assertNotIn(MARKER, str(caught.exception))
        self.assertNotIn(ENV['PRIVATE_READ_TOKEN'], str(caught.exception))
        self.assertNotIn(ENV['PUBLIC_WRITE_TOKEN'], str(caught.exception))
        self.assertNotIn(('PUT', INDEX), self.api.requests)

    def test_inventory_matches_historical_names(self):
        # Digests cover only newline-separated, sorted names in both published profiles.
        for key, expected in [
            ('REQUIRED_FILES', '6ee69e74259c201728946f6690d9193fb4b86d762157fbabda368ea067e83507'),
            ('REQUIRED_LINKS', '6b98f1451c8c6c7bed80701c474bd9b6be0359ad67e577adb53b94f52eea2349'),
        ]:
            names = '\n'.join(sorted(workflow[key])).encode()
            self.assertEqual(hashlib.sha256(names).hexdigest(), expected)

    def test_every_refresh_publishes_links_for_current_ids_in_legacy_schema(self):
        self.api.run()
        old_files = self.api.index['profiles']['pvp']['files']
        next(iter(old_files.values()))['url'] = 'https://fixture.invalid/?' + MARKER
        self.api.requests.clear()
        expected_paths = []
        expected_profiles = {}
        for profile, rows in self.api.rows.items():
            files = {}
            for row in rows:
                if row['size'] < LIMIT:
                    continue
                path = f'/repos/aleksus95-design/{profile}/releases/assets/{row["id"]}'
                url = signed_url() + f'&asset={profile}-{row["id"]}'
                self.api.faults['GET', path] = [http_error(302, {'Location': url})]
                expected_paths.append(path)
                files[row['name']] = {'url': url, 'expires': NOW + 7200, 'size': row['size'],
                                      'sha256': row['digest'].removeprefix('sha256:')}
            expected_profiles[profile.lower()] = {'release': TAG, 'files': files}
        self.assertIn('Validated 66 private asset links', self.api.run().splitlines())
        self.assertEqual(self.api.puts[1]['sha'], 'previous-blob')
        self.assertCountEqual([path for method, path in self.api.requests if '/releases/assets/' in path],
                              expected_paths)
        self.assertEqual(self.api.index, {'schema': 1, 'linkExpiryVersion': 2, 'generated': NOW,
                                          'profiles': expected_profiles})

    def test_identical_reupload_uses_new_asset_id(self):
        self.api.run()
        row = next(r for r in self.api.rows['PvE'] if r['size'] >= LIMIT)
        root = '/repos/aleksus95-design/PvE/releases/assets/'
        old_path = root + str(row['id'])
        old_entry = self.api.index['profiles']['pve']['files'][row['name']]
        row['id'] = 999
        new_path = root + '999'
        new_url = signed_url() + '&asset=999'
        self.api.faults['GET', new_path] = [http_error(302, {'Location': new_url})]
        self.api.requests.clear()
        self.api.run()
        self.assertNotIn(('GET', old_path), self.api.requests)
        self.assertIn(('GET', new_path), self.api.requests)
        self.assertEqual(self.api.index['profiles']['pve']['files'][row['name']], {**old_entry, 'url': new_url})

    def test_additions_are_selected_per_profile(self):
        for size in (1, 2, 3, 4, 5, LIMIT):
            rows = self.api.rows['PvP']
            rows.append(asset('PvP', 'extra-' + str(size), len(rows) + 1, size))
        self.assertIn('Validated 67', self.api.run())
        files = self.api.index['profiles']
        self.assertEqual(len(files['pvp']['files']), 34)
        self.assertEqual(len(files['pve']['files']), 33)

    def test_missing_small_required_file_even_at_original_count(self):
        row = next(r for r in self.api.rows['PvP'] if r['size'] < LIMIT)
        row['name'] = 'substitute'
        self.rejected('1 required files missing')

    def test_previously_indexed_additions_can_be_removed_or_demoted(self):
        rows = self.api.rows['PvE']
        rows.extend([asset('PvE', 'demoted', 81, LIMIT), asset('PvE', 'removed', 82, LIMIT)])
        self.api.run()
        self.assertEqual(set(self.api.index['profiles']['pve']['files']),
                         workflow['REQUIRED_LINKS'] | {'demoted', 'removed'})
        rows.pop()
        rows[-1]['size'] = LIMIT - 1
        self.assertIn('Validated 66 private asset links', self.api.run())
        self.assertEqual(set(self.api.index['profiles']['pve']['files']), workflow['REQUIRED_LINKS'])
        self.assertEqual(len(self.api.puts), 2)

    def test_pending_asset_in_second_profile_aborts_refresh(self):
        self.api.rows['PvE'][-1]['state'] = 'starter'
        self.rejected('pve .*1 not uploaded')
        self.assertEqual(self.api.delays, [.15] * 33)

    def test_undersized_bundle_or_required_pak(self):
        for name in (BUNDLE, next(n for n in workflow['REQUIRED_LINKS'] if n != BUNDLE)):
            with self.subTest(name=name):
                self.api = GitHub()
                next(r for r in self.api.rows['PvP'] if r['name'] == name)['size'] -= 1
                self.rejected('1 required links missing')

    def test_missing_bundle(self):
        self.api.rows['PvP'] = [r for r in self.api.rows['PvP'] if r['name'] != BUNDLE]
        self.rejected('1 required files missing, 1 required links missing')

    def test_malformed_page_entry_is_sanitized(self):
        self.api.rows['PvP'][0] = MARKER
        self.rejected('invalid asset metadata on page 1')

    def test_reads_past_page_three_and_checks_last_page(self):
        rows = self.api.rows['PvP']
        rows.extend(asset('PvP', 'extra-' + str(i), i, 1) for i in range(81, 302))
        rows[-1]['state'] = 'starter'
        self.rejected('301 assets, 33 eligible, 1 not uploaded')

    def test_duplicate_name_or_id_across_pages(self):
        for key in ('name', 'id'):
            with self.subTest(key=key):
                self.api = GitHub()
                rows = self.api.rows['PvP']
                rows.extend(asset('PvP', 'extra-' + str(i), i, 1) for i in range(81, 102))
                rows[-1][key] = rows[0][key]
                self.rejected('duplicate asset on page 2')

    def test_invalid_digests_fail_before_put(self):
        for digest in (None, '', '0' * 64, 'sha512:' + '0' * 64, 'sha256:z', 7):
            with self.subTest(digest=digest):
                self.api = GitHub()
                next(r for r in self.api.rows['PvE'] if r['size'] >= LIMIT)['digest'] = digest
                self.rejected('pve .*missing or invalid SHA-256')

    def direct_asset(self, profile='PvP'):
        row = asset(profile, 'extra % Ü.zip', 81, LIMIT)
        row['url'] = 'https://fixture.invalid/' + MARKER
        self.api.rows[profile].insert(0, row)
        path = f'/repos/aleksus95-design/{profile}/releases/assets/81'
        stream = self.api.direct[path] = BinaryResponse()
        return row, path, stream

    def test_direct_stream_fallback_revalidates_original_asset(self):
        for profile in ('PvP', 'PvE'):
            with self.subTest(profile=profile):
                self.api = GitHub()
                row, path, stream = self.direct_asset(profile)
                self.assertIn('Validated 67 private asset links', self.api.run())
                self.assertTrue(stream.closed)
                self.assertEqual(self.api.public_requests, [row['browser_download_url']])
                self.assertEqual(self.api.metadata_requests, [path])
                browser_path = urllib.parse.urlsplit(row['browser_download_url']).path
                start = self.api.requests.index(('GET', path))
                self.assertEqual(self.api.requests[start:start + 3],
                                 [('GET', path), ('GET', browser_path), ('GET', path)])
                entry = self.api.index['profiles'][profile.lower()]['files'][row['name']]
                self.assertEqual(entry['url'], self.api.redirect)

    def test_unsafe_browser_url_is_never_requested(self):
        for change in (lambda url: url.replace('github.com', 'fixture.invalid'),
                       lambda url: url.replace('/PvP/', '/PvE/'),
                       lambda url: url.replace(TAG, 'latest'),
                       lambda url: url.replace('%20', '+'),
                       lambda url: url + '?' + MARKER,
                       lambda url: None):
            self.api = GitHub()
            row, _, stream = self.direct_asset()
            row['browser_download_url'] = change(row['browser_download_url'])
            with self.subTest(url=row['browser_download_url']):
                self.rejected()
                self.assertEqual(self.api.public_requests, [])
                self.assertEqual(self.api.metadata_requests, [])
                self.assertTrue(stream.closed)

    def test_public_download_data_is_closed_without_reading(self):
        row, _, stream = self.direct_asset()
        self.api.public_direct = BinaryResponse()
        self.rejected()
        self.assertTrue(stream.closed)
        self.assertTrue(self.api.public_direct.closed)
        self.assertEqual(self.api.public_requests, [row['browser_download_url']])

    def test_invalid_fallback_redirect_is_rejected(self):
        for location in ('https://fixture.invalid/?' + MARKER, signed_url().replace('jwt=', 'missing=')):
            with self.subTest(location=location):
                self.api = GitHub()
                row, _, stream = self.direct_asset()
                self.api.redirect = location
                self.rejected()
                self.assertTrue(stream.closed)
                self.assertEqual(self.api.public_requests, [row['browser_download_url']])

    def test_changed_fallback_metadata_aborts_publication(self):
        for key, changed in [('id', 82), ('id', 81.0), ('name', MARKER), ('size', LIMIT + 1),
                             ('digest', 'sha256:' + 'f' * 64), ('state', 'starter'),
                             ('browser_download_url', 'https://fixture.invalid/' + MARKER)]:
            with self.subTest(key=key, changed=changed):
                self.api = GitHub()
                row, path, stream = self.direct_asset()
                self.api.metadata_changes[key] = changed
                self.rejected()
                self.assertTrue(stream.closed)
                self.assertEqual(self.api.public_requests, [row['browser_download_url']])
                self.assertEqual(self.api.metadata_requests, [path])

    def test_invalid_redirects_are_sanitized(self):
        for location in (None, 'https://other.invalid/?' + MARKER, signed_url().replace('jwt=', 'missing=')):
            with self.subTest(location=location):
                self.api = GitHub()
                self.api.redirect = location
                self.rejected('invalid CDN redirect or expiry')

    def test_new_link_dropping_below_publication_lifetime_prevents_put(self):
        first = next(row for row in self.api.rows['PvP'] if row['size'] >= LIMIT)
        path = '/repos/aleksus95-design/PvP/releases/assets/' + str(first['id'])
        self.api.faults['GET', path] = [http_error(302, {'Location': signed_url(1501)})]
        open_request = self.api.open

        def delayed(request, timeout):
            if '/PvE/' in request.full_url:
                self.api.now = NOW + 2
            return open_request(request, timeout)

        with patch.object(self.api, 'open', side_effect=delayed):
            self.rejected('Insufficient link lifetime at publication')

    def test_malformed_http_headers_are_sanitized(self):
        self.api.faults[self.release] = [ValueError(MARKER)]
        self.rejected('invalid HTTP request or response')

    def test_transient_transport_and_http_retries(self):
        self.api.faults[self.release] = [urllib.error.URLError(socket.gaierror(socket.EAI_AGAIN, MARKER)),
                                         http_error(503)]
        self.api.run()
        self.assertEqual(self.api.requests.count(self.release), 3)
        self.assertEqual(self.api.delays[:2], [10, 20])

    def test_timeouts_are_bounded(self):
        self.api.faults[self.release] = [TimeoutError(MARKER) for _ in range(3)]
        self.rejected('transport failure after 3 attempt')
        self.assertEqual(self.api.delays, [10, 20])

    def test_http_rate_limits_and_permissions(self):
        for code, headers, delay in [
            (403, {}, None), (403, {'Retry-After': '37'}, 37),
            (403, {'X-RateLimit-Remaining': '0', 'X-RateLimit-Reset': str(NOW + 42)}, 42),
            (429, {}, 60), (429, {'Retry-After': '121'}, None)
        ]:
            with self.subTest(code=code, headers=headers):
                self.api = GitHub()
                self.api.faults[self.release] = [http_error(code, headers)]
                if delay is None:
                    self.rejected(f'HTTP {code}')
                    self.assertFalse(self.api.delays)
                else:
                    self.api.run()
                    self.assertEqual(self.api.delays[0], delay)

    def test_global_budget_limits_retry(self):
        self.api.faults[self.release] = [http_error(503)]
        with patch.object(time, 'monotonic', side_effect=[0, 0, 779 - 1, 779 - 1]):
            self.rejected('retry limit reached')
        self.assertEqual(self.api.delays, [])

    def test_secondary_rate_limit_in_api_error_body(self):
        message = json.dumps({'message': 'You have exceeded a SECONDARY RATE LIMIT. ' + MARKER}).encode()
        body = ErrorBody(message)
        self.api.faults[self.release] = [http_error(403, body=body)]
        output = self.api.run()
        self.assertNotIn(MARKER, output)
        self.assertTrue(body.closed)
        self.assertEqual(self.api.requests.count(self.release), 2)
        self.assertGreaterEqual(self.api.delays[0], 60)

    def test_generic_malformed_or_oversized_403_is_terminal(self):
        for raw in (json.dumps({'message': MARKER, 'other': 'secondary rate limit'}).encode(),
                    b'invalid json secondary rate limit',
                    json.dumps({'message': 'secondary rate limit' + ' ' * 8192}).encode()):
            with self.subTest(length=len(raw)):
                self.api = GitHub()
                body = ErrorBody(raw)
                self.api.faults[self.release] = [http_error(403, body=body)]
                self.rejected('HTTP 403')
                self.assertTrue(body.closed)
                self.assertEqual(self.api.requests.count(self.release), 1)
                self.assertEqual(self.api.delays, [])

    def test_write_timeout_after_server_applies_index(self):
        self.api.after_write = TimeoutError(MARKER)
        self.api.run()
        self.assertEqual(self.api.requests[-2:], [('PUT', INDEX), ('GET', INDEX)])
        self.assertEqual(len(self.api.puts), 1)

    def test_explicit_write_rate_limit_retries_same_cas_payload(self):
        for error, delay in [
                (http_error(429), 60),
                (http_error(403, {'Retry-After': '37'}), 37),
                (http_error(403, body=ErrorBody(b'{"message":"secondary rate limit"}')), 60)]:
            with self.subTest(code=error.code, delay=delay):
                self.api = GitHub()
                self.api.run()
                self.api.put_attempts.clear()
                self.api.delays.clear()
                self.api.faults['PUT', INDEX] = [error]
                self.api.run()
                first, retry = self.api.put_attempts
                self.assertEqual(json.loads(first)['sha'], 'previous-blob')
                self.assertEqual(retry, first)
                self.assertEqual(self.api.requests[-3:], [('PUT', INDEX), ('GET', INDEX), ('PUT', INDEX)])
                self.assertEqual(self.api.delays[-1], delay)

    def test_publication_retry_requires_same_index_sha(self):
        self.api.run()
        previous = self.api.index
        self.api.put_attempts.clear()
        self.api.faults['PUT', INDEX] = [http_error(429)]

        def update_blob(delay):
            if delay >= 1:
                self.api.blob_sha = 'another-blob'

        with self.assertRaisesRegex(RuntimeError, 'Index changed before write retry'):
            self.api.run(sleep=update_blob)
        self.assertEqual(len(self.api.put_attempts), 1)
        self.assertEqual(self.api.requests[-2:], [('PUT', INDEX), ('GET', INDEX)])
        self.assertIs(self.api.index, previous)

    def test_publication_retry_requires_link_lifetime_after_wait(self):
        for lifetime, extra_wait in [(1550, 0), (1561, 2)]:
            with self.subTest(lifetime=lifetime, extra_wait=extra_wait):
                self.api = GitHub()
                self.api.run()
                previous = self.api.index
                self.api.put_attempts.clear()
                self.api.redirect = signed_url(lifetime)
                self.api.faults['PUT', INDEX] = [http_error(429, {'Retry-After': '60'})]

                def advance(delay):
                    if delay >= 1:
                        self.api.now += delay + extra_wait

                with self.assertRaisesRegex(RuntimeError, '(?i)lifetime'):
                    self.api.run(sleep=advance)
                self.assertEqual(len(self.api.put_attempts), 1)
                self.assertIs(self.api.index, previous)
                if extra_wait:
                    self.assertEqual(self.api.now, NOW + 60 + extra_wait)

    def test_publication_retries_respect_attempt_limit_and_deadline(self):
        for limited_by_deadline in (False, True):
            with self.subTest(limited_by_deadline=limited_by_deadline):
                self.api = GitHub()
                self.api.faults['PUT', INDEX] = [http_error(429) for _ in range(3)]

                def elapsed():
                    return 720 if limited_by_deadline and self.api.put_attempts else 0

                with patch.object(time, 'monotonic', side_effect=elapsed):
                    with self.assertRaisesRegex(RuntimeError, 'retry limit reached'):
                        self.api.run()
                self.assertEqual(len(self.api.put_attempts), 1 if limited_by_deadline else 3)
                self.assertEqual(self.api.delays.count(60), 0 if limited_by_deadline else 2)
                self.assertEqual(self.api.puts, [])

    def test_uncertain_write_with_different_readback_is_not_replayed(self):
        self.api.run()
        original = self.api.index
        self.api.requests.clear()
        self.api.faults['PUT', INDEX] = [http_error(503)]
        self.api.rows['PvP'].append(asset('PvP', 'extra', 81, LIMIT))
        with self.assertRaisesRegex(RuntimeError, 'unconfirmed after readback'):
            self.api.run()
        self.assertEqual(self.api.requests.count(('PUT', INDEX)), 1)
        self.assertIs(self.api.index, original)

    def test_write_permission_denial_or_conflict_is_terminal(self):
        for code in (403, 409):
            with self.subTest(code=code):
                self.api = GitHub()
                self.api.faults['PUT', INDEX] = [http_error(code, body=ErrorBody(b'{"message":"Forbidden"}'))]
                with self.assertRaisesRegex(RuntimeError, f'HTTP {code}'):
                    self.api.run()
                self.assertEqual(self.api.requests.count(('PUT', INDEX)), 1)
                self.assertEqual(self.api.requests[-1], ('PUT', INDEX))


if __name__ == '__main__':
    unittest.main()
