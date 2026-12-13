from __future__ import annotations

import queue
import threading
import unittest

from civitai_gui import CivitaiGui


class GuiProtocolTests(unittest.TestCase):
    def test_versioned_downloader_events_are_parsed(self):
        gui = CivitaiGui.__new__(CivitaiGui)
        gui.events = queue.Queue()
        gui.progress_snapshot_lock = threading.Lock()
        gui.progress_snapshot = None
        gui.progress_marker_pending = False
        gui._handle_child_line('GUI_EVENT {"version":1,"type":"download-count","count":8}')
        gui._handle_child_line(
            'GUI_EVENT {"version":1,"type":"page-progress","page":2,"downloaded":8,"skipped":4,"api_items":20}'
        )
        self.assertEqual(gui.events.get_nowait(), ("progress-snapshot",))
        self.assertEqual(gui.progress_snapshot, ("download-progress", 2, 8, 4, 20))

    def test_invalid_or_unknown_events_are_diagnostic(self):
        gui = CivitaiGui.__new__(CivitaiGui)
        gui.events = queue.Queue()
        gui.progress_snapshot_lock = threading.Lock()
        gui.progress_snapshot = None
        gui.progress_marker_pending = False
        gui._handle_child_line('GUI_EVENT {"version":99,"type":"unknown"}')
        event = gui.events.get_nowait()
        self.assertEqual(event[0], "log")
        self.assertIn("Некорректное событие", event[1])

    def test_zip_progress_uses_versioned_event(self):
        gui = CivitaiGui.__new__(CivitaiGui)
        gui.events = queue.Queue()
        gui.progress_snapshot_lock = threading.Lock()
        gui.progress_snapshot = None
        gui.progress_marker_pending = False
        gui._handle_zip_line('GUI_EVENT {"version":1,"type":"zip-progress","packed":10,"total":40}')
        self.assertEqual(gui.events.get_nowait(), ("progress-snapshot",))
        self.assertEqual(gui.progress_snapshot, ("zip-progress", 10, 40))


if __name__ == "__main__":
    unittest.main()
