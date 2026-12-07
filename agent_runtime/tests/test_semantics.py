import json
from pathlib import Path
import shutil
import tempfile
import unittest
from DeepSeekRP.agent_runtime.tests.support.p0.scripts.evaluate_semantics import cache_observation, evaluate


class EvidenceSemantics(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        source = Path(__file__).resolve().parent / 'fixtures/p0'
        for name in ['provider-semantic.json','image-negative-control.json','provider-direct.json','files-diagnostic.json','files-model-field-diagnostic.json']:
            shutil.copyfile(source / name, self.root / name)

    def test_cache_zero_positive_and_absent_are_distinct(self):
        self.assertEqual(cache_observation({'input_tokens_details':{'cached_tokens':0}})['state'],'zero')
        self.assertEqual(cache_observation({'input_tokens_details':{'cached_tokens':128}})['state'],'nonzero_hit')
        self.assertEqual(cache_observation({})['state'],'unknown')
        self.assertEqual(cache_observation({'input_tokens_details':{'cached_tokens':None}})['state'],'invalid')

    def test_http_200_does_not_override_missing_image_or_tool_effect(self):
        self.assertEqual(evaluate(self.root)['image_semantics']['status'],'PASS')
        path = self.root / 'provider-semantic.json'
        data = json.loads(path.read_text())
        index = json.loads((self.root / 'image-negative-control.json').read_text())['source_request_index']
        for message in data['requests'][index]['input']:
            if isinstance(message.get('content'),list):
                message['content'] = [b for b in message['content'] if b.get('type') != 'input_image']
        data['deliveries'] = []
        self.assertTrue(all(r['http_status'] == 200 for r in data['wireResponses']))
        path.write_text(json.dumps(data))
        result = evaluate(self.root)
        self.assertEqual(result['image_semantics']['status'],'FAIL')
        self.assertEqual(result['tool_semantics']['status'],'FAIL')

    def test_text_without_actual_reasoning_is_unverified(self):
        path = self.root / 'provider-semantic.json'
        data = json.loads(path.read_text())
        for response in data['wireResponses']:
            response['output_raw'] = [x for x in response.get('output_raw',[]) if x.get('type') != 'reasoning']
        path.write_text(json.dumps(data))
        self.assertEqual(evaluate(self.root)['reasoning']['status'],'UNVERIFIED')
