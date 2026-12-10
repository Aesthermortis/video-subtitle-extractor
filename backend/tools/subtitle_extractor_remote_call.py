import multiprocessing
from enum import Enum
from queue import Empty

from backend.tools.process_manager import ProcessManager


class Command(Enum):
    FINISH = 0,
    PROGRESS = 1,
    LOG = 2,
    MANAGE_PROCESS = 3,
    ERROR = 4,
    SUBTITLES = 5,
    PREPARED = 6,

class SubtitleExtractorRemoteCall:
    """Run one extraction in a child process and dispatch its events on the caller's thread."""

    def __init__(self):
        self.queue = multiprocessing.Queue()
        self.callbacks = {}
        self.output_path = None
        self.output_digest = None
        self.process = None
        self._review = None

    def start(
        self, video_path, *, output_path=None, sub_area=None, options=None, messages=None,
        publication_directory=None,
    ):
        if self.process is not None:
            raise RuntimeError("The extraction process has already started.")
        if Command.PREPARED in self.callbacks:
            self._review = multiprocessing.Queue()
        process = multiprocessing.Process(
            target=_run_extraction,
            args=(
                self.queue, video_path, output_path, sub_area, options, messages,
                Command.SUBTITLES in self.callbacks, self._review, publication_directory,
            ),
        )
        process.start()
        self.process = process
        ProcessManager.instance().add_process(process, name=process.pid)

    @property
    def exit_code(self):
        return None if self.process is None else self.process.exitcode

    def dispatch_pending(self):
        """Dispatch a bounded batch on the caller's thread. Return True once drained."""
        for _ in range(128):
            try:
                cmd, args = self.queue.get_nowait()
            except Empty:
                return True
            if cmd == Command.FINISH:
                self.output_path, self.output_digest = args
                return True
            callback = self.callbacks.get(cmd)
            if callback:
                callback(*args)
        return False

    def cancel(self):
        process = self.process
        if process is not None and process.is_alive():
            manager = ProcessManager.instance()
            # Terminate the tree while the parent can still be resolved by its PID.
            manager.terminate_by_pid(process.pid)
            if process.is_alive():
                manager.terminate_by_process(process)
            process.join(timeout=3)
            if process.is_alive():
                raise RuntimeError("Could not stop the extraction process.")

    def close(self):
        self.cancel()
        manager = ProcessManager.instance()
        if self.process is not None:
            manager.remove_process(self.process.pid)
            self.process.join()
            self.process.close()
            self.process = None
        self.queue.close()
        if self._review is not None:
            self._review.close()

    def publish(self, cues):
        if self._review is None:
            raise RuntimeError("This extraction does not accept a subtitle document.")
        self._review.put(cues)

    def register_update_progress_callback(self, callback):
        self.callbacks[Command.PROGRESS] = callback

    def register_log_callback(self, callback):
        self.callbacks[Command.LOG] = callback
    
    def register_manage_process_callback(self, callback):
        self.callbacks[Command.MANAGE_PROCESS] = callback

    def register_error_callback(self, callback):
        self.callbacks[Command.ERROR] = callback

    def register_subtitle_callback(self, callback):
        self.callbacks[Command.SUBTITLES] = callback

    def register_prepared_callback(self, callback):
        self.callbacks[Command.PREPARED] = callback

    @staticmethod
    def remote_call_update_progress(queue, progress_ocr, progress_frame_extract, progress_total, isFinished, progress_post=0):
        queue.put((Command.PROGRESS, (progress_ocr, progress_frame_extract, progress_total, isFinished, progress_post,)))

    @staticmethod
    def remote_call_append_log(queue, *args):
        queue.put((Command.LOG, (*args,)))

    @staticmethod
    def remote_call_finish(queue, output_path, digest):
        queue.put((Command.FINISH, (output_path, digest)))
        
    @staticmethod
    def remote_call_catch_error(queue, e):
        queue.put((Command.ERROR, (e,)))

    @staticmethod
    def remote_call_manage_process(queue, pid):
        queue.put((Command.MANAGE_PROCESS, (pid,)))


def _run_extraction(
    queue, video_path, output_path, sub_area, options, messages, stream_subtitles,
    review, publication_directory,
):
    published_path = None
    digest = None
    remote = SubtitleExtractorRemoteCall
    try:
        from backend.main import SubtitleExtractor

        def subtitles(closed, provisional):
            queue.put((Command.SUBTITLES, (closed, provisional)))

        def before_publish(path):
            from backend.desktop_subtitles import read_review, write_extraction_review

            extracted = read_review(path)["cues"]
            queue.put((Command.PREPARED, (extracted,)))
            return write_extraction_review(path, review.get(), extracted)

        extractor = SubtitleExtractor(
            video_path,
            options=options,
            messages=messages,
            subtitle_listener=subtitles if stream_subtitles else None,
            before_publish=before_publish if review is not None else None,
            publication_directory=publication_directory,
        )
        if output_path is not None:
            extractor.subtitle_output_path = output_path
        extractor.sub_area = sub_area
        extractor.add_progress_listener(
            lambda *progress: remote.remote_call_update_progress(queue, *progress)
        )
        extractor.append_output = lambda *args: remote.remote_call_append_log(queue, args)
        extractor.manage_process = lambda pid: remote.remote_call_manage_process(queue, pid)
        extractor.run()
        published_path = extractor.subtitle_output_path
        digest = extractor.subtitle_digest
    except Exception as error:
        remote.remote_call_catch_error(queue, str(error))
        raise
    finally:
        remote.remote_call_finish(queue, published_path, digest)
        ProcessManager.instance().terminate_all()
