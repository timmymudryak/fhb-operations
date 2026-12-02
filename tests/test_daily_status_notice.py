from datetime import datetime,timezone,timedelta
import json,os,sys,tempfile,unittest
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"deployment/oracle"))
from operations_dm import daily_health_issue

class DailyHealth(unittest.TestCase):
    def test_shared_reader_accepts_existing_tc_identity_and_message_direction(self):
        from leo_http import endpoint
        self.assertIn("/users?status=active",endpoint("leo_users_list",{"status":"active"}))
        self.assertIn("direction=outbound",endpoint("leo_messages_list",{"direction":"outbound"}))

    def test_new_retries_stay_quiet_old_missed_run_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            cloud=Path(tmp);daily=cloud/"daily-evidence";daily.mkdir()
            now=datetime(2026,12,2,22,tzinfo=timezone.utc)
            (daily/"health.json").write_text("{}")
            lock=daily/"scan.lock"; lock.touch(); os.utime(lock,(now.timestamp(),now.timestamp()))
            self.assertIsNone(daily_health_issue(cloud,now))
            self.assertIn("overdue",daily_health_issue(cloud,now+timedelta(hours=3)))
            state={"last_complete":{"date":"2026-12-02","execution":"2","receipt":"r.json"}}
            (daily/"state.json").write_text(json.dumps(state))
            self.assertIsNone(daily_health_issue(cloud,now+timedelta(hours=3)))
            (cloud/"field-writer-enrollment.json").touch()
            (daily/"r.json").write_text(json.dumps({"finished_at":now.isoformat()}))
            (daily/"writer-health.json").write_text(json.dumps({"status":"Incomplete","scan_execution":"2"}))
            self.assertIsNone(daily_health_issue(cloud,now))
            self.assertIn("field updates",daily_health_issue(cloud,now+timedelta(hours=3)))
