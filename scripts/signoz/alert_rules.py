"""SigNoz alert rules for the TDPdf signing server (Documenso on doodlessd).

Everything here is written against what the host actually sends: the backup job
(service.name = ``doodlessd-backup``, backup/lib-otlp.sh) and the signing server
itself (service.name = ``documenso``, fork patches 0009 and 0013), both through the
oltp-relay.

Contract details inherited from the sibling repos (oltp-relay, stfoa-function):

* Every query MUST return a ``value`` column and a ``ts`` column, with ``ts`` the
  constant below and first in the ``GROUP BY``. Without ``ts`` the evaluator logs
  ``query result is nil`` forever and the rule looks healthy while being dead.
* Threshold ``op: '1'`` is Above and cannot be inverted, so absence is written as
  "hours since last success" compared Above a limit.
* ClickHouse returns NO rows when a ``GROUP BY`` has no input, so a rule about
  something disappearing needs a sentinel row in a ``UNION ALL``; otherwise the
  total outage the rule exists for yields an empty result and silence.
* A fingerprint subquery that is JOINed must say ``SELECT DISTINCT fingerprint``
  (time_series_v4 holds one row per series per hour).
"""

TS = "fromUnixTimestamp64Nano({{.start_timestamp_nano}}) AS ts"

SERVICE = "doodlessd-backup"

#: The signing server itself (fork patch 0009: OpenTelemetry, service.name = documenso).
APP_SERVICE = "documenso"
#: signoz_index_v3.timestamp is a DateTime64, not nanoseconds: the window bounds MUST go through
#: fromUnixTimestamp64Nano() or the filter matches nothing and the rule is dead (verified live).
#: Below this many server requests in the window an error ratio is noise, not a signal.
APP_MIN_REQUESTS = 20

#: The heartbeat gauge. Confirmed 2026-10-16 (first real run after the relay key was
#: issued) to arrive under the dotted OTLP name. The underscore spelling is kept as a
#: harmless hedge against a pipeline that rewrites dots.
HEARTBEAT_METRICS = (
    "backup.last_success.timestamp",
    "backup_last_success_timestamp",
)

#: Hours of silence before the heartbeat rule fires. 36, not 25: one skipped day on
#: a daily schedule is a blip, two is a pattern (backup/README.md).
HEARTBEAT_MAX_HOURS = 36

#: A sentinel for "never reported" that is unmistakably above any real threshold.
NEVER_HOURS = 9999

_METRIC_LIST = ", ".join(f"'{m}'" for m in HEARTBEAT_METRICS)

#: Emitted by backup/doodlessd-backup.sh (emit_cert_expiry) once per successful run, one
#: series per certificate, label ``cert``. The value is the certificate's notAfter as a
#: unix timestamp. These are the two certificates whose lapse breaks signing silently.
CERT_METRIC = "tdpdf.cert.not_after"
EXPECTED_CERTS = ("signing-chain", "azure-signer")


def _cert_days_left():
    """Days remaining per certificate, from the latest sample in the last 3 days.

    The gauge is emitted daily, so the rule's own window would never contain a sample;
    this reads 3 days back (two missed runs) and takes the newest value per certificate.
    """
    return f"""SELECT cert, (argMax(v, unix_milli) - toUnixTimestamp(now())) / 86400 AS days_left
  FROM (
    SELECT s.unix_milli AS unix_milli, s.value AS v, t.cert AS cert
    FROM signoz_metrics.distributed_samples_v4 AS s
    INNER JOIN (
      SELECT DISTINCT fingerprint, JSONExtractString(labels, 'cert') AS cert
      FROM signoz_metrics.time_series_v4
      WHERE metric_name = '{CERT_METRIC}'
        AND JSONExtractString(labels, 'service.name') = '{SERVICE}'
    ) AS t ON s.fingerprint = t.fingerprint
    WHERE s.metric_name = '{CERT_METRIC}'
      AND s.unix_milli >= (toUnixTimestamp(now()) - 3 * 86400) * 1000
  )
  GROUP BY cert"""


def _cert_rule(name, severity, days, intent):
    return {
        "name": name,
        "severity": severity,
        "alert_type": "METRIC_BASED_ALERT",
        "target": 0,
        "eval_window": "1h0m0s",
        "frequency": "1h0m0s",
        "intent": intent,
        "description": (
            f"A TDPdf signing certificate has under {days} days left. Signing does not degrade "
            "gracefully: when either lapses, NEW signatures fail while the app still looks healthy. "
            "Runbook: the `cert` label of the alert names which. `signing-chain` is the SSL.com leaf "
            "in Azure Key Vault (renew there, then update NEXT_PRIVATE_SIGNING_AZURE_KV_KEY_ID and "
            "signing-chain.pem together and `docker compose up -d --force-recreate documenso`, see "
            "fork/README.md). `azure-signer` is the signer identity's client certificate (rotate the "
            "app registration credential and replace azure-signer.pem). Expiry is read from the "
            "files on doodlessd by the nightly backup, so a renewal shows up after the next run."
        ),
        "query": f"""SELECT {TS},
       toInt32(countIf(days_left < {days})) AS value
FROM (
  {_cert_days_left()}
)
GROUP BY ts""",
    }


#: Counted by the server (fork patch 0013), label ``result`` = ok | error. Cumulative, starts at 0
#: and starts again at every restart, so the query adds up the steps and never compares max with min.
MAIL_METRIC = "documenso.mail.sent"
#: Exported every minute while the server runs, whatever the traffic.
ALIVE_METRIC = "documenso.documents.stuck"
#: The relay stores and forwards, so a short SigNoz outage arrives late and must not page.
MEASURES_MAX_MINUTES = 120
#: Unix time of the last successful run of the daily erase job (fork patch 0015), exported every minute.
ERASE_METRIC = "documenso.erase.last_success"
#: Two missed days are a pattern, one is a restart at the wrong minute.
ERASE_MAX_HOURS = 50


def _app_series(metric):
    return f"""SELECT DISTINCT fingerprint, JSONExtractString(labels, 'result') AS result
    FROM signoz_metrics.time_series_v4
    WHERE metric_name = '{metric}'
      AND JSONExtractString(labels, 'service.name') = '{APP_SERVICE}'"""


RULES = [
    {
        "name": "TDPdf Backup - No successful backup in 36 hours",
        "severity": "critical",
        "alert_type": "METRIC_BASED_ALERT",
        "target": HEARTBEAT_MAX_HOURS,
        # Reads 14 days back regardless of the evaluation window: the gauge is emitted
        # once a day, so the rule's own window (1h) would never contain a sample.
        "eval_window": "1h0m0s",
        "frequency": "30m0s",
        "intent": "doodlessd has not reported a successful backup for over 36 hours",
        "description": (
            "Dead-man's switch. The backup job emits backup.last_success.timestamp only after a "
            "complete run, so this fires for every way a backup can stop: failing, masked or "
            "disabled timer, host down, or telemetry broken. It ALSO fires if the heartbeat has "
            "never arrived (value 9999), which is the state until OTLP_API_KEY is set in "
            "/etc/doodlessd-backup/backup.env and the timers are enabled. "
            "Runbook, on doodlessd: `systemctl list-timers 'doodlessd-*'`, "
            "`journalctl -u doodlessd-backup.service -n 80`, then run "
            "`sudo systemctl start doodlessd-backup.service` by hand. If the run succeeds but this "
            "stays red, the telemetry path is broken: check OTLP_API_KEY and relay-gate on :18080."
        ),
        "query": f"""SELECT {TS},
       toInt64(if(countIf(m = 1) = 0, {NEVER_HOURS},
                  (toUnixTimestamp(now()) - maxIf(unix_milli, m = 1) / 1000) / 3600)) AS value
FROM (
  SELECT s.unix_milli AS unix_milli, 1 AS m
  FROM signoz_metrics.distributed_samples_v4 AS s
  INNER JOIN (
    SELECT DISTINCT fingerprint
    FROM signoz_metrics.time_series_v4
    WHERE metric_name IN ({_METRIC_LIST})
      AND JSONExtractString(labels, 'service.name') = '{SERVICE}'
  ) AS t ON s.fingerprint = t.fingerprint
  WHERE s.metric_name IN ({_METRIC_LIST})
    AND s.unix_milli >= (toUnixTimestamp(now()) - 14 * 86400) * 1000
  UNION ALL
  SELECT 0 AS unix_milli, 0 AS m
)
GROUP BY ts""",
    },
    {
        "name": "TDPdf Backup - A backup or prune run failed",
        "severity": "critical",
        "alert_type": "LOGS_BASED_ALERT",
        # No sentinel: no ERROR rows means nothing failed, and an empty result is the
        # healthy state for this rule (the dead-man's switch above covers silence).
        "target": 0,
        "eval_window": "1h0m0s",
        "frequency": "15m0s",
        "intent": "a doodlessd backup or prune run logged an ERROR",
        "description": (
            "Emitted by the in-script ERR trap and by the systemd OnFailure handler, so it also "
            "covers OOM kills and timeouts. The log body names the failing step and carries the "
            "last lines of restic output. Runbook, on doodlessd: "
            "`journalctl -u doodlessd-backup.service -u doodlessd-prune.service -n 80`. "
            "A failed backup is a real gap in recovery points: re-run by hand once the cause is fixed."
        ),
        "query": f"""SELECT {TS},
       toInt32(count()) AS value
FROM signoz_logs.distributed_logs_v2
WHERE timestamp >= {{{{.start_timestamp_nano}}}} AND timestamp <= {{{{.end_timestamp_nano}}}}
  AND resources_string['service.name'] = '{SERVICE}'
  AND upper(severity_text) = 'ERROR'
GROUP BY ts""",
    },
    _cert_rule("TDPdf Certs - A signing certificate expires within 30 days", "warning", 30,
               "a signing certificate has less than 30 days left"),
    _cert_rule("TDPdf Certs - A signing certificate expires within 7 days", "critical", 7,
               "a signing certificate has less than 7 days left"),
    {
        "name": "TDPdf Certs - Certificate expiry is not being reported",
        "severity": "warning",
        "alert_type": "METRIC_BASED_ALERT",
        "target": 0,
        "eval_window": "1h0m0s",
        "frequency": "1h0m0s",
        "intent": "the nightly backup has not reported expiry for every signing certificate in 3 days",
        "description": (
            "The expiry rules above only see certificates that are being reported, so this counts "
            "the ones that are MISSING. Value = expected certificates (signing-chain, azure-signer) "
            "with no sample in 3 days. Causes: the cert file moved or became unreadable, CERT_FILES "
            "was dropped from /etc/doodlessd-backup/backup.env, or the backup is not running (the "
            "heartbeat rule fires too). Runbook, on doodlessd: `sudo journalctl -u doodlessd-backup "
            "-n 80 | grep -i cert`, then check CERT_FILES and `sudo openssl x509 -noout -enddate -in "
            "<path>`."
        ),
        "query": f"""SELECT {TS},
       toInt32({len(EXPECTED_CERTS)} - uniqExactIf(cert, cert != '')) AS value
FROM (
  {_cert_days_left().replace('SELECT cert, (argMax(v, unix_milli) - toUnixTimestamp(now())) / 86400 AS days_left', 'SELECT cert, 0 AS days_left')}
  UNION ALL
  SELECT '' AS cert, 0 AS days_left
)
GROUP BY ts""",
    },
    {
        "name": "TDPdf App - Server error rate above 5%",
        "severity": "critical",
        "alert_type": "TRACES_BASED_ALERT",
        "target": 5,
        "eval_window": "10m0s",
        "frequency": "5m0s",
        "intent": "more than 5% of sign.tdpdf.com server requests failed in 10 minutes",
        "description": (
            "Ratio of server spans (kind 2) that errored or answered 5xx, in percent, when there "
            f"were at least {APP_MIN_REQUESTS} requests in the window (below that it reports 0 so a "
            "quiet night cannot page). Health checks are not traced. Runbook, on doodlessd: "
            "`docker logs --tail 100 documenso-app` (the same lines are in SigNoz logs under "
            "service.name = documenso), then `curl -fsS https://sign.tdpdf.com/api/health`. If a "
            "deploy just ran, `deploy/doodlessd/deploy.sh` has already tried to roll back; check "
            "that it did."
        ),
        "query": f"""SELECT {TS},
       toInt64(if(count() >= {APP_MIN_REQUESTS},
                  ceil(100 * countIf(has_error OR toInt32OrZero(response_status_code) >= 500) / count()), 0)) AS value
FROM signoz_traces.distributed_signoz_index_v3
WHERE timestamp >= fromUnixTimestamp64Nano({{{{.start_timestamp_nano}}}}) AND timestamp <= fromUnixTimestamp64Nano({{{{.end_timestamp_nano}}}})
  AND resource_string_service$$name = '{APP_SERVICE}'
  AND kind = 2
GROUP BY ts""",
    },
    {
        "name": "TDPdf App - Slow requests (p95 above 5 s)",
        "severity": "warning",
        "alert_type": "TRACES_BASED_ALERT",
        "target": 5,
        "eval_window": "15m0s",
        "frequency": "5m0s",
        "intent": "the 95th percentile server response time on sign.tdpdf.com is above 5 seconds",
        "description": (
            "p95 duration of server spans (kind 2) in seconds, reported only with at least "
            f"{APP_MIN_REQUESTS} requests in the window. Signing and PDF sealing are the slow "
            "paths, so look there first. Runbook, on doodlessd: `docker stats --no-stream`, "
            "`docker logs --tail 100 documenso-app`, and the Azure Key Vault signing "
            "calls in fork/README.md (a slow Key Vault makes every seal slow)."
        ),
        "query": f"""SELECT {TS},
       toInt64(if(count() >= {APP_MIN_REQUESTS}, ceil(quantile(0.95)(duration_nano) / 1e9), 0)) AS value
FROM signoz_traces.distributed_signoz_index_v3
WHERE timestamp >= fromUnixTimestamp64Nano({{{{.start_timestamp_nano}}}}) AND timestamp <= fromUnixTimestamp64Nano({{{{.end_timestamp_nano}}}})
  AND resource_string_service$$name = '{APP_SERVICE}'
  AND kind = 2
GROUP BY ts""",
    },
    {
        "name": "TDPdf App - Signing mail is failing",
        "severity": "critical",
        "alert_type": "METRIC_BASED_ALERT",
        "target": 0,
        "eval_window": "1h0m0s",
        "frequency": "5m0s",
        "intent": "sign.tdpdf.com failed to send at least one email in the last hour",
        "description": (
            "Value = mails the server could not hand to the mail service in the last hour. A signer who "
            "gets no mail never learns there is a document, and the sender sees nothing wrong. Runbook, "
            "on doodlessd: `docker logs --since 1h documenso-app 2>&1 | grep -i -E 'mail|smtp'`, then "
            "check the NEXT_PRIVATE_SMTP_* settings and the mail service's status. Resend the document "
            "from its page once mail works again."
        ),
        "query": f"""SELECT {TS},
       toInt64(sum(step)) AS value
FROM (
  SELECT s.unix_milli AS unix_milli,
         if(s.value >= lagInFrame(s.value, 1, s.value) OVER w,
            s.value - lagInFrame(s.value, 1, s.value) OVER w, s.value) AS step
  FROM signoz_metrics.distributed_samples_v4 AS s
  INNER JOIN (
    {_app_series(MAIL_METRIC)}
  ) AS t ON s.fingerprint = t.fingerprint
  WHERE s.metric_name = '{MAIL_METRIC}' AND t.result = 'error'
    AND s.unix_milli >= (toUnixTimestamp(now()) - 3600) * 1000
  WINDOW w AS (PARTITION BY s.fingerprint ORDER BY s.unix_milli ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)
)
GROUP BY ts""",
    },
    {
        "name": "TDPdf App - No measures from the server for 2 hours",
        "severity": "warning",
        "alert_type": "METRIC_BASED_ALERT",
        "target": MEASURES_MAX_MINUTES,
        "eval_window": "1h0m0s",
        "frequency": "15m0s",
        "intent": "sign.tdpdf.com has sent no measures for over 2 hours",
        "description": (
            "Value = minutes since the last measure (9999 = none in a day). The other app rules read 0 "
            "when nothing arrives, so this one covers silence. Runbook: "
            "`curl -fsS https://sign.tdpdf.com/api/health`. If that fails the server is down: on doodlessd, "
            "`docker ps -a --filter name=documenso-app`. If it is healthy the telemetry path is broken: "
            "`docker logs documenso-app 2>&1 | grep -i opentelemetry`, then check the relay."
        ),
        "query": f"""SELECT {TS},
       toInt64(if(countIf(m = 1) = 0, {NEVER_HOURS},
                  (toUnixTimestamp(now()) - maxIf(unix_milli, m = 1) / 1000) / 60)) AS value
FROM (
  SELECT s.unix_milli AS unix_milli, 1 AS m
  FROM signoz_metrics.distributed_samples_v4 AS s
  INNER JOIN (
    {_app_series(ALIVE_METRIC)}
  ) AS t ON s.fingerprint = t.fingerprint
  WHERE s.metric_name = '{ALIVE_METRIC}'
    AND s.unix_milli >= (toUnixTimestamp(now()) - 86400) * 1000
  UNION ALL
  SELECT 0 AS unix_milli, 0 AS m
)
GROUP BY ts""",
    },
    {
        "name": "TDPdf App - Deleted documents are not being erased",
        "severity": "warning",
        "alert_type": "METRIC_BASED_ALERT",
        "target": ERASE_MAX_HOURS,
        "eval_window": "1h0m0s",
        "frequency": "1h0m0s",
        "intent": "documents that are due have not been erased for over 50 hours",
        "description": (
            "Value = hours since a run last left nothing undone (0 = not reported in the last hour, which the "
            "'No measures' rule covers). We promise to erase deleted documents after 120 days. It also fires when "
            "erasing is `off`, when documents are due and it is still on `dry-run`, or when more are due than one "
            "run may erase. "
            "Runbook, on doodlessd: `docker logs --since 72h documenso-app 2>&1 | grep erase-deleted`. The "
            "last line of a run has the counts; `could not erase <id>` names a document that failed. No lines at "
            "all: the job runner is stuck, check for `[JOBS]` lines. See fork/README.md, section 0015."
        ),
        "query": f"""SELECT {TS},
       toInt64(if(countIf(v > 0) = 0, 0, (toUnixTimestamp(now()) - maxIf(v, v > 0)) / 3600)) AS value
FROM (
  SELECT s.value AS v
  FROM signoz_metrics.distributed_samples_v4 AS s
  INNER JOIN (
    {_app_series(ERASE_METRIC)}
  ) AS t ON s.fingerprint = t.fingerprint
  WHERE s.metric_name = '{ERASE_METRIC}'
    AND s.unix_milli >= (toUnixTimestamp(now()) - 3600) * 1000
  UNION ALL
  SELECT toFloat64(0) AS v
)
GROUP BY ts""",
    },
]
