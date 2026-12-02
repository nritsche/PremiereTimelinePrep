import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
pytest.importorskip('PySide6')
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QMessageBox
from app.gui.main_window import MainWindow
from app.models.video_file import VideoFile


@pytest.fixture
def window():
    app = QApplication.instance() or QApplication([])
    instance = MainWindow()
    yield instance
    instance.worker = None
    instance._set_dirty(False)
    instance.close()


def test_busy_worker_keeps_window_alive_until_finished(window):
    class BusyWorker:
        interrupted = False
        def isRunning(self): return True
        def requestInterruption(self): self.interrupted = True
    worker = BusyWorker()
    window.worker = worker
    event = QCloseEvent()
    window.closeEvent(event)
    assert not event.isAccepted()
    assert worker.interrupted
    assert window._close_pending


def test_unsaved_close_cancel_preserves_review(window, monkeypatch):
    window._set_dirty()
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.Cancel)
    event = QCloseEvent()
    window.closeEvent(event)
    assert not event.isAccepted()
    assert window.dirty


def test_undated_clip_can_be_edited_and_inclusion_marks_dirty(window, tmp_path):
    video = VideoFile(str(tmp_path / 'missing.mov'), 'missing.mov', 1)
    window._scan_completed([video])
    assert window.edit_timestamp_button.isEnabled()
    window._set_dirty(False)
    from PySide6.QtCore import Qt
    window.table.item(0, 0).setCheckState(Qt.Unchecked)
    assert window.dirty
    assert video.path in window.excluded_paths


def test_cancelled_save_prevents_discard(window, monkeypatch):
    window._set_dirty()
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.Save)
    monkeypatch.setattr(window, '_save_session', lambda: False)
    assert not window._confirm_discard()


def test_project_button_saves_reloadable_review_and_scan_is_with_folders(window, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog
    from app.core.session_report import read_session_report
    video = VideoFile(str(tmp_path / 'missing.mov'), 'missing.mov', 1)
    window._scan_completed([video])
    window.excluded_paths.add(video.path)
    target = tmp_path / 'project.json'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(target), ''))
    window.export_report_button.click()
    loaded, excluded, _ = read_session_report(target)
    assert loaded[0].camera == video.camera
    assert excluded == {video.path}
    assert not window.dirty
    assert window.folder_panel.isAncestorOf(window.scan_button)


def test_folder_actions_keep_their_labels_visible(window):
    window.show()
    QApplication.instance().processEvents()
    for button in (window.add_folder_button, window.remove_folder_button, window.scan_button):
        assert button.height() >= button.fontMetrics().height() + 8
    assert window.add_folder_button.geometry().bottom() < window.remove_folder_button.geometry().top()
    assert window.remove_folder_button.geometry().bottom() < window.scan_button.geometry().top()
    assert window.folder_panel.geometry().bottom() < window.folder_toggle.geometry().top()


def test_search_is_visible_in_both_reviews_and_filters_without_changing_inclusion(window, tmp_path):
    from PySide6.QtCore import Qt
    videos = [VideoFile(str(tmp_path / 'alpha.mov'), 'Alpha.mov', 1, duration_seconds=2, width=160, height=120,
                        frame_rate=25, camera='Camera A', metadata={'ffprobe.streams': [{'codec_type': 'video'}]}),
              VideoFile(str(tmp_path / 'beta.mov'), 'beta.mov', 1, duration_seconds=2, width=160, height=120,
                        frame_rate=25, camera='Camera B', metadata={'ffprobe.streams': [{'codec_type': 'video'}]})]
    window._scan_completed(videos)
    window.show()
    QApplication.instance().processEvents()
    window.search_field.setText('  ALPHA  ')
    assert window.search_field.isVisible()
    assert window.timeline_preview.cards.count() == 1
    assert window.timeline_preview.cards.item(0).data(Qt.UserRole) == videos[0].path
    assert len(window.timeline_preview.clips) == 2
    assert not window.excluded_paths
    window.review_tabs.setCurrentIndex(1)
    QApplication.instance().processEvents()
    assert window.search_field.isVisible()
    visible = [window.table.item(row, 1).text() for row in range(window.table.rowCount())
               if not window.table.isRowHidden(row)]
    assert visible == ['Alpha.mov']
    window.search_field.setText('camera b')
    window.review_tabs.setCurrentIndex(0)
    assert window.timeline_preview.cards.count() == 1
    assert window.timeline_preview.cards.item(0).data(Qt.UserRole) == videos[1].path
    window.search_field.clear()
    assert window.timeline_preview.cards.count() == 2
    assert all(not window.table.isRowHidden(row) for row in range(window.table.rowCount()))
    window.search_field.setText('no match')
    assert window.timeline_preview.cards.count() == 0
    assert len(window.timeline_preview.clips) == 2
