"""離線測試：python3 -m unittest discover -s tests（於 skill 目錄執行；不需金鑰、不連網）。"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import tdx  # noqa: E402
import tw_freeway_cms as cli  # noqa: E402


def live(*items, age_min=1):
    return {
        "UpdateTime": (datetime.now(cli.TAIPEI) - timedelta(minutes=age_min)).isoformat(timespec="seconds"),
        "CMSLives": [{"CMSID": cid, "Status": 0, "MessageStatus": 1, "Messages": [{"Text": text, "Type": type_}]}
                     for cid, text, type_ in items],
    }


def run(*argv, data=None):
    buf = io.StringIO()
    with mock.patch.object(tdx, "fetch_live", return_value=(data or live(), False)), contextlib.redirect_stdout(buf):
        code = cli.main(list(argv))
    out = json.loads(buf.getvalue())
    assert (code == 0) == (out["status"] == "ok")
    return out


class RangeInput(unittest.TestCase):
    def test_km_range_defaults_to_both_directions(self):
        q = run("query", "--road", "3", "--from-km", "35", "--to-km", "33")["query"]
        self.assertEqual((q["directions"], q["km"], q["near"]), (["N", "S"], [33, 35], ["安坑", "中和"]))

    def test_place_order_gives_direction_and_road(self):
        q = run("query", "--from-place", "林口交流道", "--to-place", "汐止")["query"]
        self.assertEqual((q["road"], q["directions"]), ("1", ["N"]))
        self.assertEqual(run("query", "--from-place", "林口", "--to-place", "汐止", "--both-dirs")["query"]["directions"],
                         ["N", "S"])

    def test_errors_name_the_problem(self):
        for argv, status in (
            (["--from-km", "33", "--to-km", "35"], "road_required"),
            (["--road", "3", "--from-km", "33", "--to-km", "999"], "km_out_of_range"),
            (["--road", "2", "--km", "5", "--dir", "N"], "invalid_direction"),
            (["--road", "1", "--place", "坪林"], "place_not_found"),
            (["--road", "1", "--from-km", "33"], "invalid_argument"),
            (["--road", "1"], "invalid_argument"),
        ):
            with self.subTest(argv=argv):
                self.assertEqual(run("query", *argv)["status"], status)


class Results(unittest.TestCase):
    def test_event_is_selected_by_its_own_km_not_the_boards(self):
        # 看板在 20K 上游，講的是 33-35K
        out = run("query", "--road", "3", "--from-km", "33", "--to-km", "35",
                  data=live(("CMS-N3-S-20.000-M", "國3 南向33-35K壅塞 車速40以下", 7)))
        self.assertEqual([(e["category"], e["km_from"], e["km_to"]) for e in out["events"]], [("congestion", 33, 35)])

    def test_disjoint_segments_are_not_mixed(self):
        data = live(("CMS-N3-N-45.000-M", "42-37K內2線施工", 7), ("CMS-N3-N-43.000-M", "36-34K外線施工", 7),
                    ("CMS-N3-N-38.000-M", "國3北向36-34K外線施工", 7))
        events = run("query", "--road", "3", "--from-km", "33", "--to-km", "35", data=data)["events"]
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0]["km_from"], events[0]["km_to"], events[0]["boards"]), (36, 34, 2))
        self.assertFalse([t for t in events[0]["texts"] if "內2線" in t])

    def test_direction_filter_and_ignored_messages(self):
        data = live(("CMS-N1-S-30.000-M", "35-36K事故", 7), ("CMS-N1-N-40.000-M", "36-35K施工封閉", 7),
                    ("CMS-N1-S-34.000-M", "至林口約10分", 1), ("CMS-N1-S-34.500-M", "請繫安全帶", 6))
        out = run("query", "--road", "1", "--dir", "S", "--from-km", "34", "--to-km", "37", data=data)
        self.assertEqual([e["category"] for e in out["events"]], ["accident"])
        self.assertEqual(out["messages"], [])

    def test_unlocated_and_other_road_messages(self):
        data = live(("CMS-N3-S-34.000-M", "濃霧請小心駕駛", 7), ("CMS-N3-S-34.000-M", "台64西向壅塞", 7))
        msgs = run("query", "--road", "3", "--km", "34", data=data)["messages"]
        self.assertEqual([(m["category"], m["board_km"], m.get("about_road")) for m in msgs],
                         [("congestion", [34], "台64"), ("weather", [34], None)])

    def test_stale(self):
        self.assertFalse(run("query", "--road", "3", "--km", "34")["data"]["stale"])
        self.assertTrue(run("query", "--road", "3", "--km", "34", data=live(age_min=30))["data"]["stale"])


class Credentials(unittest.TestCase):
    def test_dotenv_then_missing(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {}, clear=True):
            repo = Path(d) / "repo"
            skill = repo / "skills" / "x"
            skill.mkdir(parents=True)
            (repo / ".git").mkdir()
            (Path(d) / ".env").write_text("TDX_CLIENT_ID=outside\nTDX_CLIENT_SECRET=outside\n")
            with mock.patch.object(tdx, "SKILL_DIR", skill):
                with self.assertRaises(tdx.QueryError) as cm:  # repo 以外的 .env 不讀
                    tdx.credentials()
                self.assertEqual(cm.exception.code, "missing_credentials")
                (repo / ".env").write_text('# c\nTDX_CLIENT_ID="id"\nexport TDX_CLIENT_SECRET=se=cret\n')
                self.assertEqual(tdx.credentials(), ("id", "se=cret"))


class FetchLive(unittest.TestCase):
    def test_cache_then_fallback_when_rate_limited(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"XDG_CACHE_HOME": d}), \
                mock.patch.object(tdx, "get_token", return_value="t"), mock.patch.object(tdx, "fetch") as fetch:
            fetch.return_value = {"CMSLives": []}
            tdx.fetch_live()
            self.assertEqual(tdx.fetch_live(), ({"CMSLives": []}, False))
            self.assertEqual(fetch.call_count, 1)
            fetch.side_effect = tdx.QueryError("rate_limited", "x")
            t = tdx._cache_file().stat().st_mtime
            os.utime(tdx._cache_file(), (t - 300, t - 300))
            self.assertEqual(tdx.fetch_live(), ({"CMSLives": []}, True))
            os.utime(tdx._cache_file(), (t - 3600, t - 3600))
            with self.assertRaises(tdx.QueryError):
                tdx.fetch_live()


if __name__ == "__main__":
    unittest.main()
