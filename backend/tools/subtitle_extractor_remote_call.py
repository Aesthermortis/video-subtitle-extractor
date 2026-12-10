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

class SubtitleExtractorRemoteCall:
    """Run one extraction in a child process and dispatch its events on the caller's thread."""

    def __init__(self):
        self.queue = multiprocessing.Queue()
        self.callbacks = {}
        self.output_path = None
        self.process = None

    def start(
        self, video_path, *, output_path=None, sub_area=None, options=None, messages=None
    ):
        if self.process is not None:
            raise RuntimeError("The extraction process has already started.")
        process = multiprocessing.Process(
            target=_run_extraction,
            args=(self.queue, video_path, output_path, sub_area, options, messages),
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
                self.output_path = args[0]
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

    def register_update_progress_callback(self, callback):
        self.callbacks[Command.PROGRESS] = callback

    def register_log_callback(self, callback):
        self.callbacks[Command.LOG] = callback
    
    def register_manage_process_callback(self, callback):
        self.callbacks[Command.MANAGE_PROCESS] = callback

    def register_error_callback(self, callback):
        self.callbacks[Command.ERROR] = callback

    @staticmethod
    def remote_call_update_progress(queue, progress_ocr, progress_frame_extract, progress_total, isFinished, progress_post=0):
        queue.put((Command.PROGRESS, (progress_ocr, progress_frame_extract, progress_total, isFinished, progress_post,)))

    @staticmethod
    def remote_call_append_log(queue, *args):
        queue.put((Command.LOG, (*args,)))

    @staticmethod
    def remote_call_finish(queue, output_path):
        queue.put((Command.FINISH, (output_path,)))
        
    @staticmethod
    def remote_call_catch_error(queue, e):
        queue.put((Command.ERROR, (e,)))

    @staticmethod
    def remote_call_manage_process(queue, pid):
        queue.put((Command.MANAGE_PROCESS, (pid,)))


def _run_extraction(queue, video_path, output_path, sub_area, options, messages):
    published_path = None
    remote = SubtitleExtractorRemoteCall
    try:
        from backend.main import SubtitleExtractor

        extractor = SubtitleExtractor(video_path, options=options, messages=messages)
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
    except Exception as error:
        remote.remote_call_catch_error(queue, str(error))
        raise
    finally:
        remote.remote_call_finish(queue, published_path)
        ProcessManager.instance().terminate_all()
