import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from weskill.request_budget import NativeRequestBudget
from weskill.runtime_settings import DEFAULTS, cleanup_logs, read_settings, save_settings
from weskill.server import create_server


class RuntimeSettingsTests(unittest.TestCase):
    def test_live_policy_change_preserves_existing_quota(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'budget.db'
            now=[1000.0]
            def sleep(seconds):now[0]+=seconds
            budget=NativeRequestBudget(path,clock=lambda:now[0],sleep=sleep,jitter=lambda low,high:high)
            self.assertEqual(read_settings(path),DEFAULTS)
            save_settings({'requests_per_minute':1,'cooldown_min_seconds':0.2,'cooldown_max_seconds':0.5},path)
            with budget.operation('fixture') as receipt:
                self.assertEqual(receipt['limit'],1)
                self.assertEqual(receipt['cooldown_seconds'],0.5)
            self.assertEqual(now[0],1000.5)
            self.assertEqual(budget.delay_or_reserve('fixture'),59.5)
            save_settings({'requests_per_minute':2,'cooldown_min_seconds':0,'cooldown_max_seconds':0},path)
            # The same budget instance and a new process instance share the live settings and counters.
            self.assertEqual(budget.snapshot()['used'],1)
            with NativeRequestBudget(path,clock=lambda:now[0],sleep=sleep,jitter=lambda low,high:high).operation('fixture') as receipt:
                self.assertEqual(receipt['limit'],2)
                self.assertEqual(receipt['cooldown_seconds'],0)
            self.assertEqual(budget.snapshot()['used'],2)
            self.assertEqual(budget.delay_or_reserve('fixture'),59.5)

    def test_zero_quota_disables_only_the_quota(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'budget.db'
            save_settings({'requests_per_minute':0,'cooldown_min_seconds':0,'cooldown_max_seconds':0},path)
            budget=NativeRequestBudget(path,clock=lambda:1000,jitter=lambda low,high:0,
                                       sleep=lambda seconds:self.fail('No delay expected'))
            for _ in range(30):
                with budget.operation('fixture'):pass
            self.assertEqual(budget.snapshot()['used'],30)
            self.assertEqual(budget.snapshot()['retry_after_seconds'],0)

    def test_invalid_settings_do_not_replace_valid_file(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'budget.db'
            save_settings(DEFAULTS,path)
            for invalid in ({'cooldown_min_seconds':4}, {'cooldown_max_seconds':float('nan')},
                            {'requests_per_minute':-1}, {'requests_per_minute':1.5},
                            {'log_retention_days':0}):
                with self.subTest(invalid=invalid),self.assertRaises(ValueError):save_settings(invalid,path)
                self.assertEqual(read_settings(path),DEFAULTS)

    def test_retention_removes_only_expired_request_diagnostics(self):
        with tempfile.TemporaryDirectory() as root:
            state=Path(root);(state/'native').mkdir();(state/'research').mkdir()
            expired=['request-outer.json','native/request-inner.json']
            preserved=['request-recent.json','send-ledger.json','native/send-ledger.json','research/request-evidence.json','service.log']
            for name in expired+preserved:
                path=state/name;path.write_text('{}')
                os.utime(path,(0,0))
            os.utime(state/'request-recent.json',(10*86400,10*86400))
            (state/'request-link.json').symlink_to(state/'send-ledger.json')
            self.assertEqual(cleanup_logs(state,now=10*86400),{'request_logs':2,'log_retention_days':7})
            self.assertTrue(all((state/name).exists() for name in preserved))
            self.assertTrue((state/'request-link.json').is_symlink())
            self.assertEqual(cleanup_logs(state,now=10*86400)['request_logs'],0)


class RuntimeToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_policy_tools_work_without_starting_native_service(self):
        with tempfile.TemporaryDirectory() as root,patch.dict(os.environ,{'XDG_STATE_HOME':root}):
            class Backend:
                state_dir=Path(root)/'operations'
                def ensure_service(self):raise AssertionError('Must not start WeChat')
            server=create_server(Path('/nonexistent/client'),Backend())
            _,result=await server.call_tool('configure_runtime',{'requests_per_minute':7,'cooldown_min_seconds':0,'cooldown_max_seconds':0,'log_retention_days':2})
            self.assertEqual(result['requests_per_minute'],7)
            _,actual=await server.call_tool('get_runtime_settings',{})
            self.assertEqual(actual,result)
            _,result=await server.call_tool('cleanup_logs',{})
            self.assertEqual(result,{'request_logs':0,'log_retention_days':2})
