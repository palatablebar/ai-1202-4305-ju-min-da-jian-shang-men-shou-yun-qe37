from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))

from bulkyround.desk import Desk, principal
from bulkyround.domain import sample_document


class Workspace(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name)/'desk.sqlite3'
        self.desk = Desk(self.path)
        self.case = sample_document()
        self.at = self.case['at']
        self.reader = principal('reader','testing-desk')
        self.operator = principal('operator','testing-owner')

    def install_catalog(self):
        self.desk.stage(self.case['feed'])
        return self.desk.release({'batch':self.case['feed']['batch'],'expected':0,'aliases':self.case['aliases'],'at':self.at})

    def install_observations(self):
        return [self.desk.update(note) for note in self.case['before']]
