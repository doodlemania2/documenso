"""Pins the shape and channel of every SigNoz rule defined in scripts/signoz/.

Run: python3 -m unittest discover -s tests/signoz -v   (standard library only)

SigNoz accepts a rule whose query lacks a ``ts`` column and then never fires it,
and a name collision makes the applier overwrite a sibling rule. Both are silent,
so both are pinned. The channel is pinned because a rule that names none is
refused, and one that names the wrong channel pages the wrong audience.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts", "signoz"))
import apply_alert_rules  # noqa: E402
import alert_rules  # noqa: E402
from alert_rules import RULES  # noqa: E402

REQUIRED = {"name", "severity", "alert_type", "target", "eval_window",
            "frequency", "intent", "description", "query"}


class RuleShape(unittest.TestCase):
    def test_there_are_rules(self):
        self.assertGreaterEqual(len(RULES), 5)

    def test_names_unique_and_prefixed(self):
        names = [r["name"] for r in RULES]
        self.assertEqual(len(names), len(set(names)))
        for n in names:
            self.assertTrue(n.startswith("TDPdf "), n)

    def test_required_keys_and_severity(self):
        for r in RULES:
            self.assertFalse(REQUIRED - r.keys(), r["name"])
            self.assertIn(r["severity"], {"warning", "critical"}, r["name"])

    def test_every_query_returns_ts_and_value(self):
        for r in RULES:
            self.assertIn("AS ts", r["query"], r["name"])
            self.assertIn("AS value", r["query"], r["name"])
            self.assertIn("GROUP BY ts", r["query"], r["name"])

    def test_every_query_is_scoped_to_one_of_our_services(self):
        for r in RULES:
            scoped = (f"'{alert_rules.SERVICE}'" in r["query"]
                      or f"'{alert_rules.APP_SERVICE}'" in r["query"])
            self.assertTrue(scoped, r["name"])

    def test_app_rules_exist_and_ignore_quiet_windows(self):
        by = {r["name"]: r for r in RULES}
        for n in ("TDPdf App - Server error rate above 5%", "TDPdf App - Slow requests (p95 above 5 s)"):
            self.assertEqual(by[n]["alert_type"], "TRACES_BASED_ALERT")
            self.assertIn(f"count() >= {alert_rules.APP_MIN_REQUESTS}", by[n]["query"])
            self.assertIn("timestamp >= fromUnixTimestamp64Nano(", by[n]["query"])

    def test_measure_rules(self):
        by = {r["name"]: r for r in RULES}
        mail = by["TDPdf App - Signing mail is failing"]["query"]
        self.assertIn("t.result = 'error'", mail)
        self.assertIn("lagInFrame", mail)  # a restart resets the counter
        # Silence must produce a row, or the rule about silence stays silent.
        self.assertIn("UNION ALL", by["TDPdf App - No measures from the server for 2 hours"]["query"])

    def test_erase_rule_reads_the_measure_the_server_sends(self):
        rule = {r["name"]: r for r in RULES}["TDPdf App - Deleted documents are not being erased"]
        self.assertEqual(rule["target"], 50)
        self.assertIn("UNION ALL", rule["query"])
        patch = os.path.join(HERE, "..", "..", "fork", "patches", "0015-erase-deleted-documents.patch")
        self.assertIn(f"gaugeMeasure('{alert_rules.ERASE_METRIC}'", open(patch, encoding="utf-8").read())

    def test_runbooks_name_the_real_container(self):
        for r in RULES:
            self.assertNotIn("documenso-documenso-1", r["description"], r["name"])

    def test_description_carries_a_runbook(self):
        for r in RULES:
            self.assertIn("Runbook", r["description"], r["name"])

    def test_heartbeat_rule_has_a_never_reported_sentinel(self):
        q = next(r for r in RULES if "No successful backup" in r["name"])["query"]
        self.assertIn("UNION ALL", q)
        self.assertIn("9999", q)


class CertRules(unittest.TestCase):
    def test_cert_rules_exist_with_expected_severities(self):
        by = {r["name"]: r["severity"] for r in RULES}
        self.assertEqual(by["TDPdf Certs - A signing certificate expires within 30 days"], "warning")
        self.assertEqual(by["TDPdf Certs - A signing certificate expires within 7 days"], "critical")
        self.assertIn("TDPdf Certs - Certificate expiry is not being reported", by)

    def test_metric_and_certs_match_what_the_backup_script_emits(self):
        script = open(os.path.join(HERE, "..", "..", "backup", "doodlessd-backup.sh")).read()
        example = open(os.path.join(HERE, "..", "..", "backup", "backup.env.example")).read()
        self.assertIn(f'"{alert_rules.CERT_METRIC}"', script)
        for cert in alert_rules.EXPECTED_CERTS:
            self.assertIn(f"{cert}=", example)

    def test_not_reported_rule_has_a_sentinel_row(self):
        q = next(r for r in RULES if "not being reported" in r["name"])["query"]
        self.assertIn("UNION ALL", q)
        self.assertIn("uniqExactIf", q)


class Channel(unittest.TestCase):
    def test_default_channel_is_ntfy_tdpdf(self):
        self.assertEqual(apply_alert_rules.CHANNEL, "ntfy-tdpdf")

    def test_payload_attaches_to_that_channel_by_name(self):
        for r in RULES:
            p = apply_alert_rules.to_payload(r)
            spec = p["condition"]["thresholds"]["spec"][0]
            self.assertEqual(spec["channels"], ["ntfy-tdpdf"], r["name"])
            self.assertEqual(p["alert"], r["name"])
            self.assertEqual(p["labels"]["severity"], r["severity"])

    def test_no_retired_channel_left_in_scripts(self):
        for fn in ("alert_rules.py", "apply_alert_rules.py"):
            text = open(os.path.join(HERE, "..", "..", "scripts", "signoz", fn)).read().lower()
            self.assertNotIn("mattermost", text, fn)


if __name__ == "__main__":
    unittest.main()
