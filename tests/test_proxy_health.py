import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import proxy_health
import telegram_notifier

TAIPEI_TZ = timezone(timedelta(hours=8))

TEST_NODES = [
    {"id": "nas_entry", "name": "NAS 入口 (lovebaby-proxy)", "host": "192.168.68.58", "port": 443, "role": "entry"},
    {"id": "vps_primary", "name": "主跳板 (vps-1016)", "host": "100.85.96.12", "port": 443, "role": "primary"},
    {"id": "vps_backup", "name": "備援跳板 (twlite3)", "host": "100.90.208.90", "port": 443, "role": "backup"},
]


class ProxyHealthTests(unittest.TestCase):
    def test_check_proxy_nodes_retries_transient_failure(self):
        attempts = {"100.85.96.12": 0}

        def fake_probe(host, port, *, server_hostname, timeout):
            if host == "100.85.96.12":
                attempts[host] += 1
                if attempts[host] == 1:
                    return False, 5000, "TimeoutError: timed out"
            return True, 42, None

        results = proxy_health.check_proxy_nodes(
            TEST_NODES, retry_delay=0, probe_fn=fake_probe, sleep_fn=lambda _: None
        )
        self.assertTrue(all(item["ok"] for item in results))
        self.assertEqual(attempts["100.85.96.12"], 2)

    def test_record_node_health_single_vps_failure_throttling_and_recovery(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = Path(tmpdir) / "node_alert_state.json"
            sent_messages: list[str] = []
            cfg = {"enabled": True, "silence_interval_hours": 6}

            def fake_send(msg: str) -> bool:
                sent_messages.append(msg)
                return True

            t0 = datetime(2026, 12, 10, 14, 15, 0, tzinfo=TAIPEI_TZ)
            primary_down = [
                {"id": "nas_entry", "name": "NAS 入口 (lovebaby-proxy)", "host": "192.168.68.58", "port": 443, "role": "entry", "ok": True, "duration_ms": 30, "error": None},
                {"id": "vps_primary", "name": "主跳板 (vps-1016)", "host": "100.85.96.12", "port": 443, "role": "primary", "ok": False, "duration_ms": 5000, "error": "TimeoutError: timed out"},
                {"id": "vps_backup", "name": "備援跳板 (twlite3)", "host": "100.90.208.90", "port": 443, "role": "backup", "ok": True, "duration_ms": 400, "error": None},
            ]

            # 1st failure -> alerts immediately with degraded-backup context
            res1 = telegram_notifier.record_node_health(
                primary_down, state_file=state_file, config=cfg, send_fn=fake_send, now_dt=t0
            )
            self.assertEqual(res1["alerted"], ["vps_primary"])
            self.assertEqual(len(sent_messages), 1)
            self.assertIn("備援運作中", sent_messages[0])
            self.assertIn("主跳板 (vps-1016)", sent_messages[0])
            self.assertIn("100.85.96.12:443", sent_messages[0])

            # 1h later -> silenced, no new message
            res2 = telegram_notifier.record_node_health(
                primary_down,
                state_file=state_file,
                config=cfg,
                send_fn=fake_send,
                now_dt=t0 + timedelta(hours=1),
            )
            self.assertEqual(res2["alerted"], [])
            self.assertEqual(len(sent_messages), 1)

            # 6h later -> reminder sent with fail_count=3
            res3 = telegram_notifier.record_node_health(
                primary_down,
                state_file=state_file,
                config=cfg,
                send_fn=fake_send,
                now_dt=t0 + timedelta(hours=6),
            )
            self.assertEqual(res3["alerted"], ["vps_primary"])
            self.assertEqual(len(sent_messages), 2)
            self.assertIn("連續失敗 <b>3</b> 次", sent_messages[1])

            # Recovery -> sends recovery notification and clears state
            all_ok = [
                {**item, "ok": True, "error": None}
                for item in primary_down
            ]
            res4 = telegram_notifier.record_node_health(
                all_ok,
                state_file=state_file,
                config=cfg,
                send_fn=fake_send,
                now_dt=t0 + timedelta(hours=7),
            )
            self.assertEqual(res4["recovered"], ["vps_primary"])
            self.assertEqual(len(sent_messages), 3)
            self.assertIn("已恢復正常", sent_messages[2])
            self.assertIn("共異常 <b>3</b> 次", sent_messages[2])

            # Healthy again -> silent
            res5 = telegram_notifier.record_node_health(
                all_ok,
                state_file=state_file,
                config=cfg,
                send_fn=fake_send,
                now_dt=t0 + timedelta(hours=8),
            )
            self.assertEqual(res5, {"alerted": [], "recovered": []})
            self.assertEqual(len(sent_messages), 3)

    def test_record_node_health_both_vps_down_marks_no_available_path(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = Path(tmpdir) / "node_alert_state.json"
            sent_messages: list[str] = []
            cfg = {"enabled": True, "silence_interval_hours": 6}

            both_down = [
                {"id": "nas_entry", "name": "NAS 入口 (lovebaby-proxy)", "host": "192.168.68.58", "port": 443, "role": "entry", "ok": True, "duration_ms": 30, "error": None},
                {"id": "vps_primary", "name": "主跳板 (vps-1016)", "host": "100.85.96.12", "port": 443, "role": "primary", "ok": False, "duration_ms": 5000, "error": "TimeoutError: timed out"},
                {"id": "vps_backup", "name": "備援跳板 (twlite3)", "host": "100.90.208.90", "port": 443, "role": "backup", "ok": False, "duration_ms": 5000, "error": "ConnectionRefusedError: refused"},
            ]

            res = telegram_notifier.record_node_health(
                both_down, state_file=state_file, config=cfg, send_fn=lambda m: (sent_messages.append(m), True)[1]
            )
            self.assertEqual(res["alerted"], ["vps_primary", "vps_backup"])
            self.assertIn("無可用路徑", sent_messages[0])
            self.assertIn("100.85.96.12:443", sent_messages[0])
            self.assertIn("100.90.208.90:443", sent_messages[0])


if __name__ == "__main__":
    unittest.main()
