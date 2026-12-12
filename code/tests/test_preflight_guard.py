"""Offline safety checks: refused deployment must not delete an existing lab."""
import importlib.util,json,os,pathlib,sys,tempfile,unittest
from unittest.mock import patch
os.environ.setdefault('AZURE_SUBSCRIPTION_ID','00000000-0000-0000-0000-000000000000')
spec=importlib.util.spec_from_file_location('lab_under_test',pathlib.Path(__file__).resolve().parents[1]/'run_lab.py')
lab=importlib.util.module_from_spec(spec);spec.loader.exec_module(lab)

class PreflightGuard(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='nx-azure-guard-')
        self.root=pathlib.Path(self.tmp.name)
        self.ledger=self.root/'resource-ledger.json'
        self.state={'subscription':lab.SUB,'cleanup_verified':False,'resource_group':'owned-unit-test'}
        self.ledger.write_text(json.dumps(self.state))
        self.out_patch=patch.object(lab,'OUT',self.root);self.out_patch.start()
        self.ledger_patch=patch.object(lab,'LEDGER',self.ledger);self.ledger_patch.start()
        self.argv_patch=patch.object(sys,'argv',['run_lab.py','deploy']);self.argv_patch.start()

    def tearDown(self):
        self.argv_patch.stop();self.ledger_patch.stop();self.out_patch.stop();self.tmp.cleanup()

    def test_existing_running_group_is_preserved(self):
        with patch.object(lab,'az',return_value=True),patch.object(lab,'cleanup') as cleanup:
            with self.assertRaisesRegex(RuntimeError,'Existing ledger group still exists'):
                lab.main()
            cleanup.assert_not_called()
        self.assertEqual(json.loads(self.ledger.read_text()),self.state)

    def test_other_subscription_is_preserved_without_cloud_calls(self):
        self.state['subscription']='11111111-1111-1111-1111-111111111111'
        self.ledger.write_text(json.dumps(self.state))
        with patch.object(lab,'az') as azure,patch.object(lab,'cleanup') as cleanup:
            with self.assertRaisesRegex(RuntimeError,'another subscription'):
                lab.main()
            azure.assert_not_called();cleanup.assert_not_called()

    def test_new_partial_attempt_enters_cleanup(self):
        def partial():
            self.ledger.write_text(json.dumps({'created_at':'new-attempt','subscription':lab.SUB}))
            raise RuntimeError('partial deployment failed')
        with patch.object(lab,'deploy',side_effect=partial),patch.object(lab,'cleanup') as cleanup:
            with self.assertRaisesRegex(RuntimeError,'partial deployment failed'):
                lab.main()
            cleanup.assert_called_once_with({'created_at':'new-attempt','subscription':lab.SUB})

if __name__=='__main__':unittest.main()
