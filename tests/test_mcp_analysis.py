import unittest
from unittest import mock

from studio import analysis, mcp_server


class GetAnalysisSamplingTest(unittest.TestCase):
    def test_long_series_are_downsampled_without_error(self):
        server = mcp_server.Server.__new__(mcp_server.Server)
        fake = {'name': 'long.mp4', 'motion': [0.1] * 1000, 'scenes': [1.0, 2.0]}
        with mock.patch.object(server, '_file', return_value='long.mp4', create=True), \
                mock.patch.object(analysis, 'analyze', return_value=fake):
            result = server.t_get_analysis({'file': 'long.mp4'})
        self.assertLessEqual(len(result['motion']), 240)
        self.assertEqual(result['motion_sample_step'], 5)
        self.assertEqual(result['scenes'], [1.0, 2.0])
        self.assertNotIn('scenes_sample_step', result)


if __name__ == '__main__':
    unittest.main()
