#!/usr/bin/env python3
"""Exercise both real hostname transitions and the narrow ACME exception."""

import copy
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import yaml


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("gitops", ROOT / "scripts/validate-gitops.py")
gitops = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gitops)


class HostnameCutoverTest(unittest.TestCase):
    def test_both_hostname_transitions_and_missing_rollout_detection(self):
        for primary in (gitops.PREVIOUS_HOST, gitops.CUTOVER_HOST):
            with self.subTest(primary=primary), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / "charts").symlink_to(ROOT / "charts", target_is_directory=True)
                (root / "values").mkdir()
                values = gitops.load_one(ROOT / "values/prod.yaml")
                values["site"]["primaryHost"] = primary
                (root / "values/prod.yaml").write_text(yaml.safe_dump(values))
                rendered = subprocess.check_output([
                    "helm", "template", "canasta-wikiapiary", str(root / "charts/canasta"),
                    "-f", str(root / "values/prod.yaml"),
                ], text=True)
                current = list(yaml.safe_load_all(rendered))
                _, hosts, tls_hosts = gitops.validate_site_values(values)
                gitops.validate_rendered(current, primary, hosts, tls_hosts)
                target = gitops.render_cutover(root, hosts, tls_hosts, current)
                for component, checksum in (
                    ("caddy", "checksum/caddy-config"),
                    ("web", "checksum/site-hosts"),
                    ("jobrunner", "checksum/site-hosts"),
                    ("varnish", "checksum/varnish-config"),
                ):
                    broken = copy.deepcopy(target)
                    original = gitops.find_one(current, "Deployment", f"-{component}")
                    changed = gitops.find_one(broken, "Deployment", f"-{component}")
                    changed["spec"]["template"]["metadata"]["annotations"][checksum] = (
                        original["spec"]["template"]["metadata"]["annotations"][checksum]
                    )
                    result = subprocess.CompletedProcess([], 0, yaml.safe_dump_all(broken), "")
                    with patch.object(gitops.subprocess, "run", return_value=result):
                        with self.assertRaisesRegex(RuntimeError, "must change"):
                            gitops.render_cutover(root, hosts, tls_hosts, current)

                policy = gitops.find_one(current, "NetworkPolicy", "-acme-solver")
                self.assertEqual(policy["metadata"]["namespace"], "bunkerweb")
                self.assertEqual(policy["spec"]["podSelector"], {
                    "matchLabels": {"acme.cert-manager.io/http01-solver": "true"}
                })
                rule = policy["spec"]["ingress"][0]
                self.assertEqual(rule["ports"], [{"port": 8089, "protocol": "TCP"}])
                self.assertEqual(rule["from"][0], {"namespaceSelector": {
                    "matchLabels": {"kubernetes.io/metadata.name": "ingress-nginx"}
                }})
                self.assertTrue(all(peer["ipBlock"]["cidr"].endswith("/32") for peer in rule["from"][1:]))
                self.assertEqual(policy["spec"]["policyTypes"], ["Ingress"])


if __name__ == "__main__":
    unittest.main()
