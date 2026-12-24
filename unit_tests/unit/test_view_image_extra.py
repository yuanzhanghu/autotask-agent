"""Extra tests for tools/view_image.py: sniff_media_type, exception paths."""
import os
import shutil
import tempfile
import unittest

from tools import view_image


class TestSniffMediaType(unittest.TestCase):
    def test_sniff_png(self):
        self.assertEqual(view_image._sniff_media_type(b'\x89PNG\r\n\x1a\nrest'), 'image/png')

    def test_sniff_jpeg(self):
        self.assertEqual(view_image._sniff_media_type(b'\xff\xd8\xff\x00rest'), 'image/jpeg')

    def test_sniff_gif87(self):
        self.assertEqual(view_image._sniff_media_type(b'GIF87arest'), 'image/gif')

    def test_sniff_gif89(self):
        self.assertEqual(view_image._sniff_media_type(b'GIF89arest'), 'image/gif')

    def test_sniff_webp(self):
        # RIFF header + WEBP signature at offset 8.
        data = b'RIFF\x00\x00\x00\x00WEBP' + b'x'
        self.assertEqual(view_image._sniff_media_type(data), 'image/webp')

    def test_sniff_bmp(self):
        self.assertEqual(view_image._sniff_media_type(b'BM' + b'\x00' * 20), 'image/bmp')

    def test_sniff_unknown_falls_back_to_png(self):
        # Random bytes that don't match any signature.
        self.assertEqual(view_image._sniff_media_type(b'random garbage'), 'image/png')


class TestViewImageErrors(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_path_validation_raises_returns_error(self):
        # Force validate_file_path to raise. We can't easily trigger the
        # internal exception path with a normal filename, so patch it.
        from unittest.mock import patch
        with patch('tools.view_image.validate_file_path', side_effect=RuntimeError('boom')):
            out = view_image.execute(
                {'file_path': 'something.png', 'workdir': self.temp_dir},
                {'logger': None},
            )
        self.assertEqual(out['status'], 'error')
        self.assertIn('boom', out['message'])

    def test_generic_exception_in_local_path_returns_error(self):
        # Make os.path.getsize blow up so the outer except branch fires.
        from unittest.mock import patch
        p = os.path.join(self.temp_dir, 'cap.png')
        with open(p, 'wb') as f:
            f.write(b'\x89PNG\r\n\x1a\nx')
        logger = type('L', (), {'error': staticmethod(lambda *a, **k: None)})()
        with patch('os.path.getsize', side_effect=RuntimeError('disk gone')):
            out = view_image.execute(
                {'file_path': 'cap.png', 'workdir': self.temp_dir},
                {'logger': logger},
            )
        self.assertEqual(out['status'], 'error')
        self.assertIn('disk gone', out['message'])


if __name__ == '__main__':
    unittest.main()
