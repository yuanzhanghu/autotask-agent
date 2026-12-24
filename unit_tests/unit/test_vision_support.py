"""Tests for deciding whether the configured model gets the view_image tool."""
import unittest
from unittest.mock import patch

from openai.types import Model

from modules.ai_handler import AIHandler
from modules.task_orchestrator import TaskOrchestrator


def _model(id, **extra):
    return Model.model_validate({'id': id, 'object': 'model', 'created': 0, 'owned_by': 'x', **extra})


LISTING = [
    _model('z-ai/glm-5.3', architecture={'input_modalities': ['text']}),
    _model('z-ai/glm-5.3-flash', architecture={'input_modalities': ['text', 'image', 'video']}),
    _model('glm-5.3', modalities={'input': ['text']}),
    _model('glm-5.3-flash', modalities={'input': ['text', 'image/png']}),
    _model('bare'),
]


class TestSupportsImages(unittest.TestCase):
    def _check(self, model, **list_behaviour):
        with patch('modules.ai_handler.openai.OpenAI') as openai_cls:
            openai_cls.return_value.models.list.configure_mock(**list_behaviour)
            return AIHandler(api_key='k', model=model, base_url='http://x').supports_images()

    def test_listing_decides(self):
        for model, expected in [('z-ai/glm-5.3', False), ('z-ai/glm-5.3-flash', True),
                                ('glm-5.3', False), ('glm-5.3-flash', True),
                                ('bare', None), ('missing', None)]:
            with self.subTest(model=model):
                self.assertIs(self._check(model, return_value=LISTING), expected)

    def test_request_failure_is_unknown(self):
        self.assertIsNone(self._check('glm-5.3', side_effect=RuntimeError('down')))


class TestViewImageGating(unittest.TestCase):
    def _has_view_image(self, model, supports):
        with patch('modules.ai_handler.openai.OpenAI'), \
             patch.object(AIHandler, 'supports_images', return_value=supports):
            orch = TaskOrchestrator(api_key='k', model=model, base_url='http://x')
        return 'view_image' in [t['function']['name'] for t in orch.ai_handler.tools]

    def test_provider_answer_beats_name(self):
        self.assertTrue(self._has_view_image('glm-5.3-flash', True))
        self.assertFalse(self._has_view_image('some-model', False))

    def test_unknown_falls_back_to_name(self):
        self.assertFalse(self._has_view_image('glm-5.3-flash', None))
        self.assertTrue(self._has_view_image('some-model', None))


if __name__ == '__main__':
    unittest.main()
