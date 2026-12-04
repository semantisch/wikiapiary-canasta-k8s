#!/usr/bin/env python3
"""Guard the runtime, storage and search wiring required by the RC2 migration."""
from pathlib import Path
import subprocess
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[1]


class Canasta5Wiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.documents = list(yaml.safe_load_all(subprocess.check_output([
            'helm','template','canasta-wikiapiary',str(ROOT/'charts/canasta'),
            '-f',str(ROOT/'values/prod.yaml'),'-f',str(ROOT/'values/canasta5-rc2.yaml')],text=True)))

    def resource(self,kind,suffix):
        return next(d for d in self.documents if d and d['kind']==kind and d['metadata']['name'].endswith(suffix))

    def test_exact_runtime_and_php_configuration(self):
        for component in ('-web','-jobrunner'):
            pod = self.resource('Deployment',component)['spec']['template']['spec']
            container = pod['containers'][0]
            self.assertEqual(container['image'], 'ghcr.io/canastawiki/canasta:5.0.0-rc.2@sha256:c3bea245ced65b2c4fb290c2b82ea8792dc2e1594879a203d66124a253958ca7')
            paths = [m['mountPath'] for m in container['volumeMounts'] if m['mountPath'].startswith('/etc/php/')]
            self.assertTrue(paths)
            self.assertTrue(all(path.startswith('/etc/php/8.4/') for path in paths),paths)
        job = self.resource('Deployment','-jobrunner')['spec']['template']['spec']['containers'][0]
        self.assertIn('maintenance/run.php runJobs',' '.join(job['args']))
        env = self.resource('ConfigMap','-env')['data']
        self.assertEqual(env['MW_ENABLE_JOB_RUNNER'],'false')

    def test_new_database_volume_and_temporary_files(self):
        db = self.resource('StatefulSet','-db')
        self.assertNotIn('volumeClaimTemplates',db['spec'])
        spec = db['spec']['template']['spec']
        volume = next(v for v in spec['volumes'] if v['name']=='db-data')
        self.assertEqual(volume['persistentVolumeClaim']['claimName'],'wikiapiary-db-canasta5')
        mounts = {v['mountPath']:v for v in spec['containers'][0]['volumeMounts']}
        self.assertEqual(mounts['/var/lib/mysql']['subPath'],'data')
        self.assertEqual(mounts['/var/lib/mysql-temp']['subPath'],'temporary')
        self.assertEqual(mounts['/var/lib/mysql-temp']['name'],'db-data')
        self.assertIn('--tmpdir=/var/lib/mysql-temp',spec['containers'][0]['args'])
        self.assertEqual(spec['initContainers'][0]['name'],'prepare-database-temporary-files')
        for kind in ('startupProbe','readinessProbe','livenessProbe'):
            command = ' '.join(spec['containers'][0][kind]['exec']['command'])
            self.assertIn('--protocol=TCP',command)
            self.assertIn('SELECT 1',command)
            self.assertNotIn('mariadb-admin',command)

    def test_opensearch_is_private_and_persistent(self):
        search = self.resource('StatefulSet','-opensearch')
        self.assertEqual(search['spec']['volumeClaimTemplates'][0]['spec']['storageClassName'],'grid-hcloud-volumes')
        self.assertIn('opensearch:3.10.1@sha256:',search['spec']['template']['spec']['containers'][0]['image'])
        policy = self.resource('NetworkPolicy','opensearch-internal-only')['spec']
        self.assertEqual(policy['ingress'],[{'from':[{'podSelector':{}}],'ports':[{'protocol':'TCP','port':9200}]}])
        service = self.resource('Service','opensearch')['spec']
        self.assertEqual(service['clusterIP'],'None')
        self.assertNotIn('externalIPs',service)

    def test_application_compatibility_settings(self):
        web = self.resource('ConfigMap','-web-config')['data']
        settings = web['settings--wikis--main--98ParserCompatibility.php']
        self.assertIn("$wgCirrusSearchServers = [ 'opensearch' ];",settings)
        self.assertIn('$wgUseParsoidParser = false;',settings)
        self.assertIn('/wiki/Special:URIResolver/',web['settings--global--04LegacyExtensions.php'])

    def test_candidate_cannot_receive_public_traffic_or_change_old_shared_files(self):
        subprocess.run(['python3',str(ROOT/'operations/canasta5/render-production-candidate.py')],check=True,capture_output=True)
        service, database = list(yaml.safe_load_all((ROOT/'artifacts/candidate-database.yaml').read_text()))
        self.assertEqual(service['metadata']['name'],'db-canasta5')
        self.assertEqual(service['spec']['selector'],{'app':'wikiapiary-canasta5-candidate-db'})
        self.assertEqual(database['metadata']['labels'],service['spec']['selector'])
        self.assertEqual(database['spec']['volumes'][0]['persistentVolumeClaim']['claimName'],'wikiapiary-db-canasta5')
        job = yaml.safe_load((ROOT/'artifacts/candidate-schema-job.yaml').read_text())
        self.assertNotIn('app.kubernetes.io/component',job['spec']['template']['metadata']['labels'])
        spec = job['spec']['template']['spec']
        container = spec['containers'][0]
        volumes = {v['name']:v for v in spec['volumes']}
        mounts = {m['name']:m for m in container['volumeMounts']}
        self.assertEqual(volumes['user-extensions']['persistentVolumeClaim']['claimName'],'wikiapiary-db-canasta5')
        self.assertEqual(mounts['user-extensions']['subPath'],'candidate-extensions')
        self.assertIn('emptyDir',volumes['cache-warm'])
        for name in ('images','user-extensions','user-skins','public-assets'):
            self.assertTrue(mounts[name]['readOnly'])
        self.assertFalse(any('secretRef' in x for x in container['envFrom']))
        configs = list(yaml.safe_load_all((ROOT/'artifacts/candidate-configmaps.yaml').read_text()))
        web = next(c['data'] for c in configs if c['metadata']['name'].endswith('-web-config-candidate'))
        self.assertIn("$wgCachePrefix = 'wikiapiary_canasta5_candidate';",web['settings--wikis--main--99UpgradeReadOnly.php'])


if __name__ == '__main__':
    unittest.main()
