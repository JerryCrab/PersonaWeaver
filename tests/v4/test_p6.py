"""P6 发布资源与默认配置合同；只使用合成临时目录，不启动 dsh。"""
import copy
import json
from pathlib import Path
import tempfile
import tomllib
import unittest
from DeepSeekRP.personaweaver.config import DEFAULT, ConfigService
from DeepSeekRP.scripts.package import manifests

ROOT = Path(__file__).resolve().parents[2]

class PackagingContracts(unittest.TestCase):
    def test_default_environment_name_and_existing_explicit_name(self):
        with tempfile.TemporaryDirectory(prefix='pw-p6-config-') as directory:
            path=Path(directory)/'config.json'
            config=ConfigService(path)
            self.assertEqual(config.get()['model']['api_key_env'],'PW_MODEL_KEY')
            value=copy.deepcopy(DEFAULT)
            value['model']['api_key_env']='PW_SYNTHETIC_ISOLATED_KEY'
            path.write_text(json.dumps(value))
            self.assertEqual(ConfigService(path).get()['model']['api_key_env'],'PW_SYNTHETIC_ISOLATED_KEY')
            self.assertEqual(json.loads(path.read_text()),value)

    def test_zip_and_wheel_cover_locked_production_resources(self):
        files=manifests()
        product=json.loads((ROOT/'agent_runtime/product-lock.json').read_text())
        wheel=tomllib.loads((ROOT/'pyproject.toml').read_text())['tool']['setuptools']['package-data']['DeepSeekRP']
        for name in product['sha256']:
            name='agent_runtime/'+name
            self.assertIn(name,files['personaweaver-agent'])
            self.assertIn(name,files['personaweaver-core'])
            self.assertIn(name,wheel)
        for entries in files.values():
            for name in entries:
                self.assertTrue((ROOT/name).is_file(),name)
                self.assertFalse(set(Path(name).parts)&{'data','tests','evidence','experiments','launcher'},name)
        self.assertNotIn('dsh',json.loads((ROOT/'agent_runtime/package.json').read_text()))
        self.assertNotIn('product_files',json.loads((ROOT/'agent_runtime/runtime-lock.json').read_text()))

class RefineBoundaries(unittest.TestCase):
    def test_utf16_append_replay_gap_and_conflict(self):
        from DeepSeekRP.personaweaver.request_evidence import append_output
        text='a😀'
        self.assertEqual(append_output(text,{'output_offset':3,'output_append':'尾'}),'a😀尾')
        self.assertEqual(append_output(text,{'output_offset':1,'output_append':'😀'}),text)
        with self.assertRaisesRegex(ValueError,'output_increment_gap'):
            append_output(text,{'output_offset':4,'output_append':'尾'})
        with self.assertRaisesRegex(ValueError,'output_increment_conflict'):
            append_output(text,{'output_offset':1,'output_append':'别'})

    def test_validation_checks_unselected_sections_without_mutation(self):
        from DeepSeekRP.personaweaver.asset_validation import configuration, validate_package
        current=copy.deepcopy(DEFAULT)
        current['enabled']=True
        current['napcat']['enabled']=True
        package=dict(format_version=1,product_version='4.0.1',exported_at='synthetic',
                     sections={'config':configuration(current)})
        original=copy.deepcopy(package)
        target=validate_package(package,['config'],current)
        self.assertFalse(target['enabled'])
        self.assertFalse(target['napcat']['enabled'])
        self.assertTrue(current['enabled'])
        self.assertEqual(package,original)
        package['sections']['prompts']=[dict(name='unknown',revision=1,text='synthetic')]
        with self.assertRaisesRegex(ValueError,'asset_prompt_fields_or_duplicate'):
            validate_package(package,['config'],current)

    def test_production_static_modules_are_served_and_packaged(self):
        import re
        from DeepSeekRP.adapters.web.server import STATIC
        assets=ROOT/'adapters/web/static'
        core=manifests()['personaweaver-core']
        for path in assets.glob('*.js'):
            for name in re.findall(r'from [\'\"]\./([^\'\"]+)[\'\"]',path.read_text()):
                self.assertIn(name,STATIC,path.name)
                self.assertIn('adapters/web/static/'+name,core)
