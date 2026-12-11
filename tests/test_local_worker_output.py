"""Worker output is intentionally visible locally, bounded, and never persisted."""
from __future__ import annotations

import asyncio
import io
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import nexus_diagnostics as journal
from nexus_local_output import (LOCAL_OUTPUT_WARNING, MAX_LINE_CHARS,
                                MAX_PIPE_LINE_BYTES, TRUNCATED, async_iter_worker_lines,
                                iter_worker_lines, local_command, local_exception,
                                local_line, print_worker_exception)


class LocalWorkerOutputTests(unittest.TestCase):
    def test_command_and_exception_are_local_but_not_journal_fields(self):
        private = 'PRIVATE-INPUT-PATH "<img src=x>"'
        command, cwd = local_command(['worker', '--files', private], '/local/cwd')
        self.assertIn('worker', command.text)
        self.assertIn('PRIVATE-INPUT-PATH', command.text)
        self.assertIn('/local/cwd', cwd.text)
        self.assertIn('altyazı', LOCAL_OUTPUT_WARNING)
        self.assertIn('kimlik bilgileri', LOCAL_OUTPUT_WARNING)
        with tempfile.TemporaryDirectory() as tmp:
            recorder = journal.DiagnosticRecorder('manual', root=Path(tmp))
            try:
                try:
                    raise RuntimeError(private)
                except RuntimeError as exc:
                    self.assertIn(private, local_exception(exc).text)
                    with mock.patch('sys.stdout', new_callable=io.StringIO) as output:
                        print_worker_exception(exc, 'TEST')
                        self.assertIn(private, output.getvalue())
                        self.assertIn('Traceback', output.getvalue())
                    recorder.record('worker_error', worker='manual', exc=exc)
            finally:
                recorder.close()
            self.assertNotIn('PRIVATE-', recorder.path.read_text(encoding='utf-8'))

    def test_line_is_bounded_and_terminal_control_codes_are_not_executable(self):
        line = local_line('\x1b]8;;https://example.invalid/key\x07text\x1b]8;;\x07 '\
                          '\x1b[31msecret\x1b[0m\x00 <img src=x>')
        self.assertNotIn('\x1b', line.text)
        self.assertNotIn('\x00', line.text)
        self.assertIn('secret', line.text)
        self.assertIn('<img src=x>', line.text)  # rendered only as escaped text
        self.assertLessEqual(len(local_line('x' * 99999).text), MAX_LINE_CHARS + len(TRUNCATED))
        self.assertTrue(local_line('x' * 99999).text.endswith(TRUNCATED))

    def test_reader_flushes_carriage_return_progress_and_caps_no_newline_input(self):
        data = b'progress 1\rprogress 2\n' + b'x' * 25000 + b'\nHTTP 403\n'
        lines = list(iter_worker_lines(io.BytesIO(data), chunk_size=13))
        self.assertEqual(lines[:2], ['progress 1', 'progress 2'])
        self.assertEqual(lines[-1], 'HTTP 403')
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[2].endswith(TRUNCATED))
        self.assertLess(len(lines[2]), 9000)

    def test_async_reader_drains_megabyte_line_with_bounded_chunks_and_keeps_following_error(self):
        class AsyncPipe:
            def __init__(self, content):
                self.source = io.BytesIO(content)
                self.max_read = 0
            async def read(self, count):
                self.max_read = max(self.max_read, count)
                return self.source.read(count)

        async def scenario():
            pipe = AsyncPipe(b'x' * 1_000_000 + b'\r'
                             + 'Türkçe HTTP 403 PRIVATE-TOKEN'.encode() + b'\n')
            lines = [line async for line in async_iter_worker_lines(pipe, chunk_size=13)]
            self.assertEqual(len(lines), 2)
            self.assertLessEqual(len(lines[0]), MAX_PIPE_LINE_BYTES + len(TRUNCATED))
            self.assertTrue(lines[0].endswith(TRUNCATED))
            self.assertEqual(lines[1], 'Türkçe HTTP 403 PRIVATE-TOKEN')
            self.assertEqual(pipe.max_read, 13)
        asyncio.run(scenario())
        with self.assertRaises(ValueError):
            list(iter_worker_lines(io.BytesIO(b'bad'), chunk_size=MAX_PIPE_LINE_BYTES + 1))


if __name__ == '__main__':
    unittest.main()
