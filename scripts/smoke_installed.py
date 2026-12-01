"""Smoke-test an installed wheel, with checkout imports and user state excluded."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--model-dir',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--host', type=Path, help='Also test a native host copied outside the source checkout')
    args=parser.parse_args()
    model_dir=args.model_dir.resolve()
    output=args.output.resolve()
    checkout=Path(__file__).resolve().parents[1]
    host = args.host.resolve() if args.host else None
    previous=Path.cwd()
    sys.path=[entry for entry in sys.path if entry and Path(entry).resolve() not in {checkout,checkout/'scripts'}]
    with tempfile.TemporaryDirectory(prefix='neuroshell_install_') as state:
        os.environ['NEUROSHELL_DATA_DIR']=state
        os.environ['NEUROSHELL_MODEL_DIR']=str(model_dir)
        os.chdir(state)
        try:
            from importlib.resources import files

            import config
            from cpp_engine import cpp_engine_core
            from intelligence.native_engine import NativeEngine
            assert 'site-packages' in config.__file__
            assert 'site-packages' in cpp_engine_core.__file__
            engine=NativeEngine()
            assert engine.get_status()['ready'],engine.get_status()
            assert not (files('ui')/'web/index.html').is_file()
            assert (files('scripts.train')/'action_catalog.json').is_file()
            result={'installed_module':config.__file__, 'model':engine.get_status(),
                    'native_extension':cpp_engine_core.__file__,
                    'retired_web_assets_absent':True,'training_catalog':True,'passed':True}
            if host:
                from core.python_runtime import module_arguments
                assert module_arguments('core.native_commands', ['list'])[4:6] == ['-m', 'core.native_commands']
                copied_host = Path(state) / host.name
                shutil.copy2(host, copied_host)
                env = dict(os.environ, NEUROSHELL_PYTHON=sys.executable, PYTHONPATH=state)
                env.pop('NEUROSHELL_ROOT', None)
                def feature(name, *values, input=''):
                    return subprocess.run([str(copied_host), '--feature', name, *values], cwd=state,
                                          env=env, input=input, capture_output=True, text=True,
                                          encoding='utf-8', timeout=30)
                registry = feature('list')
                assert registry.returncode == 0, registry.stdout + registry.stderr
                registered = json.loads(registry.stdout)['features']
                assert {'read', 'run', 'scrape', 'download'} <= set(registered)
                literal = Path(state) / "café  two's;$(literal).md"
                literal.write_text('Installed native feature works', encoding='utf-8')
                read = feature('read', literal.name)
                assert read.returncode == 0 and 'Installed native feature works' in read.stdout, read
                transformed = feature('json', '-', input='{"installed":true}')
                assert transformed.returncode == 0 and json.loads(transformed.stdout) == {'installed': True}, transformed
                missing = feature('inspect', 'does-not-exist')
                assert missing.returncode != 0
                program = Path(state) / 'installed runner.py'
                program.write_text('import sys\nprint("ARG=" + sys.argv[1])\nsys.exit(7)\n')
                ran = feature('run', program.name, "literal's;$(value)")
                assert ran.returncode == 7 and "ARG=literal's;$(value)" in ran.stdout, ran
                result['native_features'] = {'host': str(host), 'outside_checkout': True,
                                             'registry': registered, 'read': True, 'stdin': True,
                                             'missing_file_failure': True, 'runner_exit_status': True}
            output.write_text(json.dumps(result,indent=2),encoding='utf-8')
            print(json.dumps(result,indent=2))
        finally:
            module=sys.modules.get('server')
            if module:
                if hasattr(module, 'history') and module.history is not None:
                    module.history.close()
                if hasattr(module, 'llm_client') and module.llm_client is not None:
                    module.llm_client.close()
                if hasattr(module, '_terminal_workers') and module._terminal_workers is not None:
                    module._terminal_workers.shutdown()
            os.chdir(previous)


if __name__=='__main__':
    main()
