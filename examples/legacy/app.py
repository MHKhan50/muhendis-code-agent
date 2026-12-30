import imp
from datetime import datetime
import unittest


def stamp():
    return datetime.utcnow()


class T(unittest.TestCase):
    def test_x(self):
        self.assertEquals(1, 1)
