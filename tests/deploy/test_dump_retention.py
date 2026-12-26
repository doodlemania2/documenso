"""deploy.sh deletes old pre-deploy dumps (TDP-1557). Runs the real script on a temporary stack folder."""
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "deploy/doodlessd/deploy.sh"
DAY = 86400
REF = "registry.example/fleet/documenso:v2.0.0-tdp.1@sha256:" + "a" * 64

# Stands in for docker on the deploy path: healthy container, same image, a dump of one line.
FAKE_DOCKER = f"""#!/usr/bin/env bash
case "$*" in
  *State.Health.Status*) echo healthy ;;
  *Config.Image*) echo "{REF}" ;;
  *.Image*|*.Id*) echo sha256:image ;;
  *printenv*) echo documenso ;;
  *pg_dumpall*) echo "-- dump" ;;
esac
"""


class DumpRetention(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stack = Path(tmp.name) / "stack with space"
        self.dumps = self.stack / "predeploy"
        self.dumps.mkdir(parents=True)

    def dump(self, days, name=None):
        path = self.dumps / (name or f"documenso-age{days}.sql.gz")
        path.write_text("x")
        when = time.time() - days * DAY
        os.utime(path, (when, when))

    def run_script(self, *args, **env):
        return subprocess.run(["bash", str(SCRIPT), *args], cwd=self.stack, text=True, capture_output=True,
                              env={**os.environ, "STACK_DIR": str(self.stack), **env})

    def prune(self):
        result = self.run_script("prune")
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.left()

    def left(self):
        return sorted(p.name for p in self.dumps.iterdir())

    def test_deletes_dumps_older_than_30_days(self):
        for days in (1, 29.9, 30.1, 60):
            self.dump(days)
        self.assertEqual(self.prune(), ["documenso-age1.sql.gz", "documenso-age29.9.sql.gz"])

    def test_keeps_only_the_newest_when_all_are_between_30_and_45_days(self):
        for days in (31, 40, 44.9):
            self.dump(days)
        self.assertEqual(self.prune(), ["documenso-age31.sql.gz"])

    def test_newest_stays_until_45_days(self):
        self.dump(44.9)
        self.assertEqual(self.prune(), ["documenso-age44.9.sql.gz"])

    def test_newest_goes_after_45_days(self):
        self.dump(45.1)
        self.assertEqual(self.prune(), [])

    def test_keeps_at_most_five(self):
        for days in range(1, 8):
            self.dump(days)
        self.assertEqual(self.prune(), [f"documenso-age{d}.sql.gz" for d in range(1, 6)])

    def test_dry_run_lists_the_same_dumps_and_deletes_nothing(self):
        for days in (1, 2, 31, 60):
            self.dump(days)
        before = self.left()
        result = self.run_script("prune", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.left(), before)
        listed = sorted(line.rsplit("/", 1)[1] for line in result.stdout.splitlines())
        self.assertEqual(listed, ["documenso-age31.sql.gz", "documenso-age60.sql.gz"])
        self.assertEqual(self.prune(), sorted(set(before) - set(listed)))

    def test_a_mistyped_option_deletes_nothing(self):
        self.dump(60)
        self.assertNotEqual(self.run_script("prune", "--dryrun").returncode, 0)
        self.assertEqual(self.left(), ["documenso-age60.sql.gz"])

    def test_leaves_other_files_alone(self):
        self.dump(400, "notes.txt")
        self.assertEqual(self.prune(), ["notes.txt"])

    def test_empty_folder_is_fine_and_missing_folder_is_an_error(self):
        self.assertEqual(self.prune(), [])
        self.dumps.rmdir()
        self.assertNotEqual(self.run_script("prune").returncode, 0)

    def deploy(self, docker):
        fake_bin = self.stack / "bin"
        fake_bin.mkdir()
        (fake_bin / "docker").write_text(docker)
        (fake_bin / "docker").chmod(0o755)
        incoming = self.stack / "incoming"
        incoming.mkdir()
        for name in ("docker-compose.yml", "docker-compose.azure-kv.yml"):
            (incoming / name).write_text("services: {}\n")
        (incoming / "docker-compose.image.yml").write_text(f"services:\n  documenso:\n    image: {REF}\n")
        return self.run_script("incoming", PATH=f"{fake_bin}:{os.environ['PATH']}")

    def test_a_deploy_prunes_and_keeps_its_own_new_dump(self):
        self.dump(44)  # the newest until this deploy takes a new dump, so it goes now
        self.dump(10)
        result = self.deploy(FAKE_DOCKER)
        self.assertEqual(result.returncode, 0, result.stderr)
        left = self.left()
        self.assertEqual(len(left), 2, left)
        self.assertIn("documenso-age10.sql.gz", left)
        self.assertNotIn("documenso-age44.sql.gz", left)

    def test_a_dump_that_breaks_off_stops_the_deploy_and_is_not_kept(self):
        self.dump(44)
        result = self.deploy(FAKE_DOCKER.replace('echo "-- dump"', 'echo "-- half a dump"; exit 1'))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("nothing was changed", result.stderr + result.stdout)
        self.assertEqual(self.left(), ["documenso-age44.sql.gz"])
        self.assertFalse((self.stack / "docker-compose.image.yml").exists())


if __name__ == "__main__":
    unittest.main()
