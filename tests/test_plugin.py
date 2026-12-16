"""Offline checks using synthetic events, without CE, login or user files."""
import json
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import patch

from src import report, rooms

# The query path imports the packet decoder but never decompresses traffic.
# Keep the template's standard-library-only CI independent of CE's Brotli.
try:
    import brotli
except ModuleNotFoundError:
    brotli = ModuleType("brotli")
with patch.dict(sys.modules, {"brotli": brotli}):
    from src import events, library

ROOT = Path(__file__).resolve().parents[1]


def manual(room, kind="弹幕", text="测试", stamp="2025-01-02 12:00:00", **kwargs):
    payload = dict(room=room, type=kind, content=text, time=stamp, **kwargs)
    return events.manual_event(payload, 77, "测试用户")


def query(rows, **options):
    # Use only in-memory data. Do not open a lock or touch a real archive.
    db = library.Library.__new__(library.Library)
    db.raw = rows
    db._version = -1
    return db.query(options, {12: "甲", 34: "乙", 56: "丙"})


class PluginTests(unittest.TestCase):
    def test_manifest_and_documentation(self):
        manifest = json.loads((ROOT / "plugin.json").read_bytes())
        self.assertEqual(manifest["id"], "ddtracker")
        self.assertEqual(manifest["author"], "laplace-dragon")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"ddtracker-{manifest['version']}.zip", readme)
        self.assertIn("github.com/laplace-dragon/DDTracker-CE/issues", readme)
        for permission in manifest["permissions"]:
            self.assertIn(permission, readme)
        for name in ("README.md", "NOTICE.md"):
            self.assertIn("LGPL-2.1-only", (ROOT / name).read_text(encoding="utf-8"))
        self.assertIn(b"Version 2.1, February 1999", (ROOT / "LICENSE").read_bytes())

    def test_compile_all_entry_points(self):
        for path in [ROOT / "plugin.py", *sorted((ROOT / "src").rglob("*.py"))]:
            with self.subTest(path=path.name):
                compile(path.read_bytes(), str(path), "exec")

    def test_only_valid_host_bilibili_rooms(self):
        data = rooms.host_rooms([
            {"platform": "bilibili", "room_id": "12", "live": True},
            {"room_id": 34, "live": True, "live_known": False},
            {"platform": "other", "room_id": 56, "live": True},
            {"room_id": 0}, {"room_id": "bad"}, None,
        ])
        self.assertEqual(set(data), {12, 34})
        self.assertTrue(data[12]["live"])
        self.assertIsNone(data[34]["live"])

    def test_date_range_includes_entire_beijing_day(self):
        rows = [manual(room, stamp=time) for room, time in [
            (12, "2025-01-02 00:00:00"),
            (34, "2025-01-02 23:59:59.999"),
            (56, "2025-01-03 00:00:00"),
        ]]
        result = query(rows, range="自定义时间段",
                       start_date="2025-01-02", end_date="2025-01-02")
        self.assertEqual(result["count"], 2)
        self.assertEqual(set(result["names"]), {12, 34})

    def test_entry_only_room_and_search(self):
        # The dialog clears and disables the text field for an entry.
        rows = [manual(12), manual(34, text="第二条"), manual(56, "进入直播间", text="")]
        all_rows = query(rows)
        self.assertEqual(all_rows["count"], 3)
        self.assertEqual(set(all_rows["names"]), {12, 34})
        self.assertEqual(query(rows, kind="进房")["top"], [["丙", 1]])
        filtered = query(rows, search="第二条")
        self.assertEqual(filtered["top"], [["乙", 1]])
        self.assertEqual(set(filtered["names"]), {12, 34})

    def test_ranking_is_complete_and_sorted(self):
        rows = [manual(i) for i in range(100, 150)]
        rows.extend([manual(34), manual(34, text="再次互动"), manual(12)])
        result = query(rows)
        self.assertEqual(len(result["top"]), 52)
        self.assertEqual(result["top"][:2], [["乙", 2], ["甲", 1]])
        self.assertEqual(len(result["trend"]), 14)

    def test_pagination_preserves_totals(self):
        result = query([manual(12, text=str(i)) for i in range(101)], page=2)
        self.assertEqual((result["pages"], result["count"], len(result["items"])), (2, 101, 1))
        self.assertEqual(result["top"], [["甲", 101]])

    def test_manual_spend_uses_paid_total(self):
        guard = manual(12, "上舰", "舰长", quantity=2, amount=276)
        self.assertEqual(events.yuan_of(guard), 276)
        self.assertEqual(query([guard, manual(34)], kind="消费")["spend"]["total"], 276)
        with self.assertRaises(ValueError):
            manual(12, "礼物", "测试礼物", amount=-1)

    def test_transaction_deduplication(self):
        gift = events.normalize(dict(cmd="SEND_GIFT", data=dict(
            uid=77, uname="测试用户", num=1, price=1000, coin_type="gold",
            tid="one", giftName="测试礼物")), 12)
        result = events.dedupe_events([gift, dict(gift), dict(gift, transaction_id="two")])
        self.assertEqual(len(result), 2)

    def test_report_navigation(self):
        pages = report.render_pages([dict(manual(12), _yuan=0)], {"uname": "测试用户"},
                                    {12: "甲"}, 77)
        for name in ("live_report", "live_report-month", "live_report-year",
                     "live_report-month-2025-01", "live_report-year-2025"):
            self.assertIn("<html", pages[name + ".html"].lower())


if __name__ == "__main__":
    unittest.main()
