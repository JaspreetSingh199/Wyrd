"""Regression coverage for native Qt styling and MO2 theme guidance."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication, QFrame, QLabel

import main


class Mo2ThemeGuidanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_launch_page_recommends_mo2_theme_change_and_keeps_cover_art(self):
        self.assertEqual(self.app.styleSheet(), "")
        window = main.MainWindow()
        try:
            guidance = window.findChild(QLabel, "mo2ThemeGuidance")
            self.assertIsNotNone(guidance)
            self.assertIn("changing the theme", guidance.text().lower())
            self.assertIn("mod organizer 2", guidance.text().lower())
            self.assertIn("desktop environment", guidance.text().lower())

            hero = window.findChild(QFrame, "heroBanner")
            self.assertIsNotNone(hero)
            self.assertEqual(hero._artwork_name, "azura_night_hero.jpg")
            self.assertEqual(hero._fit, "cover")
        finally:
            window.close()


if __name__ == "__main__":
    unittest.main()
