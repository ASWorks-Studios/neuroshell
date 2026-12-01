"""Local command resolution must not pay for unavailable generative backends."""
from unittest.mock import Mock

import pytest

from config import Config
from core.context import ContextManager
from intelligence.translator import Translator


@pytest.fixture
def translator(tmp_path):
    config = Config()
    config.llm.provider = 'native'
    config.llm.allow_cloud_fallback = False
    context = ContextManager(config)
    context.working_directory = str(tmp_path)
    llm = Mock(config=config.llm)
    llm.generate_json.return_value = None
    history = Mock()
    history.search_commands.return_value = []
    history.get_recent.return_value = []
    instance = Translator(llm, context, history)
    instance._native_engine = Mock(translate=Mock(return_value=None), get_status=Mock(return_value={'ready': True}))
    instance._try_phrase_dictionary = Mock(return_value=None)
    return instance


def test_local_model_abstention_does_not_retry_as_a_generative_llm(translator):
    translator.context.get_context_summary = Mock(side_effect=AssertionError('no full context required'))
    result = translator.translate('organize arbitrary imaginary flux capacitors')
    assert not result.command
    assert 'local' in result.explanation.lower() and 'unavailable' not in result.explanation.lower()
    translator._native_engine.translate.assert_called_once()
    translator.llm.generate_json.assert_not_called()
    translator.context.get_context_summary.assert_not_called()


def test_exact_offline_phrase_precedes_neural_inference(translator):
    from intelligence.translator import TranslationResult
    translator._try_phrase_dictionary.return_value = TranslationResult('echo exact', .95, 'Exact offline phrase', source='offline-dictionary')
    result = translator.translate('fixture exact supported phrase')
    assert result.command == 'echo exact'
    translator._native_engine.translate.assert_not_called()
    translator.llm.generate_json.assert_not_called()


def test_local_multi_step_does_not_attempt_generation_or_partial_execution(translator):
    translator.context.get_translation_summary = Mock(side_effect=AssertionError('no prompt required'))
    result = translator.translate('show files and then organize arbitrary flux capacitors')
    assert not result.command and result.needs_disambiguation
    assert 'not supported' in result.explanation
    translator.llm.generate_json.assert_not_called()
    translator.context.get_translation_summary.assert_not_called()


@pytest.mark.parametrize('shell,command', [('powershell', 'Get-Location'), ('cmd', 'cd'), ('bash', 'pwd')])
def test_current_directory_is_an_exact_model_free_action(translator, shell, command):
    translator.context.config.default_shell = shell
    result = translator.translate('display the current working directory')
    assert result.command == command
    translator._native_engine.translate.assert_not_called()
    translator.llm.generate_json.assert_not_called()






@pytest.mark.parametrize('provider,cloud,airgap', [('native', False, False), ('native', True, True)])
def test_native_only_missing_model_has_an_accurate_diagnostic(translator, provider, cloud, airgap):
    translator.llm.config.provider = provider
    translator.llm.config.allow_cloud_fallback = cloud
    translator.llm.config.airgap_mode = airgap
    translator._native_engine.get_status.return_value = {'ready': False, 'load_errors': ['Missing model']}
    result = translator.translate('organize arbitrary imaginary flux capacitors')
    assert not result.command and 'model' in result.explanation.lower()
    assert '/status' in result.explanation
    translator.llm.generate_json.assert_not_called()


def test_legacy_provider_does_not_reenable_generation(translator):
    translator.llm.config.provider = 'openai'
    translator.llm.config.allow_cloud_fallback = True
    result = translator.translate('organize arbitrary imaginary flux capacitors')
    assert not result.command
    translator.llm.generate_json.assert_not_called()
