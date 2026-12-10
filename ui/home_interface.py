import multiprocessing
import traceback

import cv2
from PySide6 import QtWidgets
from PySide6.QtCore import QSignalBlocker, QTimer
from PySide6.QtGui import QColor, QTextCharFormat
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import CardWidget, FluentIcon, PlainTextEdit, PushButton

from backend.config import config, tr
from backend.tools.process_manager import ProcessManager
from backend.tools.subtitle_extractor_remote_call import SubtitleExtractorRemoteCall
from backend.tools.video_capture import read_video_metadata
from ui.component.task_list_component import TaskListComponent, TaskOptions, TaskStatus
from ui.component.video_display_component import VideoDisplayComponent
from ui.icon.my_fluent_icon import MyFluentIcon
from ui.setting_interface import SettingInterface


class HomeInterface(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent=parent)
        self.setObjectName("HomeInterface")
        # 初始化一些变量
        self.video_path = None
        self.video_cap = None
        self.fps = None
        self.frame_count = None
        self.frame_width = None
        self.frame_height = None

        # 添加自动滚动控制标志
        self.auto_scroll = True
        self.running_task = False
        self.running_process = None
        self.child_process_ids = set()
        self.remote_call = None
        self.process_timer = QTimer(self)
        self.process_timer.setInterval(50)
        self.process_timer.timeout.connect(self.poll_extractor)

        # 当前正在处理的任务索引
        self.current_processing_task_index = -1

        self.__init_widgets()
        print(tr["Main"]["AcceleratorWarning"])

    def __init_widgets(self):
        """创建主页面"""
        main_layout = QHBoxLayout(self)
        main_layout.setSpacing(8)
        main_layout.setContentsMargins(16, 16, 16, 16)

        # 左侧视频区域
        left_layout = QVBoxLayout()
        left_layout.setSpacing(8)

        # 创建视频显示组件
        self.video_display_component = VideoDisplayComponent(self)
        self.video_display_component.ab_sections_changed.connect(
            self.ab_sections_changed
        )
        self.video_display_component.selections_changed.connect(self.selections_changed)
        left_layout.addWidget(self.video_display_component)

        # 获取视频显示和滑块的引用
        self.video_display = self.video_display_component.video_display
        self.video_slider = self.video_display_component.video_slider
        self.video_slider.valueChanged.connect(self.slider_changed)

        # 输出文本区域
        self.output_text = PlainTextEdit()
        self.output_text.setMinimumHeight(150)
        self.output_text.setReadOnly(True)
        self.output_text.document().setDocumentMargin(10)
        # 连接滚动条值变化信号
        self.output_text.verticalScrollBar().valueChanged.connect(self.on_scroll_change)

        output_container = CardWidget(self)
        output_layout = QVBoxLayout()
        output_layout.setContentsMargins(0, 0, 0, 0)
        output_layout.addWidget(self.output_text)
        output_container.setLayout(output_layout)
        left_layout.addWidget(output_container)

        main_layout.addLayout(left_layout, 2)

        # 右侧设置区域
        right_layout = QVBoxLayout()
        right_layout.setSpacing(10)

        # 设置容器
        settings_container = CardWidget(self)
        settings_container.setLayout(SettingInterface(settings_container))
        right_layout.addWidget(settings_container)

        # 添加任务列表容器
        task_list_container = CardWidget(self)
        task_list_layout = QHBoxLayout()
        task_list_layout.setContentsMargins(0, 0, 0, 0)
        task_list_layout.setSpacing(0)
        self.task_list_component = TaskListComponent(self)
        self.task_list_component.task_selected.connect(self.on_task_selected)
        self.task_list_component.task_deleted.connect(self.on_task_deleted)
        task_list_layout.addWidget(self.task_list_component)
        task_list_container.setLayout(task_list_layout)
        right_layout.addWidget(task_list_container, 1)  # 占满剩余空间

        # 操作按钮容器
        button_container = CardWidget(self)
        button_layout = QHBoxLayout()
        button_layout.setContentsMargins(16, 16, 16, 16)
        button_layout.setSpacing(8)

        self.file_button = PushButton(tr["SubtitleExtractorGUI"]["Open"], self)
        self.file_button.setIcon(FluentIcon.FOLDER)
        self.file_button.clicked.connect(self.open_file)
        button_layout.addWidget(self.file_button)

        self.run_button = PushButton(tr["SubtitleExtractorGUI"]["Run"], self)
        self.run_button.setIcon(FluentIcon.PLAY)
        self.run_button.clicked.connect(self.run_button_clicked)
        button_layout.addWidget(self.run_button)

        self.stop_button = PushButton(tr["SubtitleExtractorGUI"]["Stop"], self)
        self.stop_button.setIcon(MyFluentIcon.Stop)
        self.stop_button.setVisible(False)
        self.stop_button.clicked.connect(self.stop_button_clicked)

        button_layout.addWidget(self.stop_button)

        button_container.setLayout(button_layout)
        right_layout.addWidget(button_container)

        main_layout.addLayout(right_layout, 1)

    def on_scroll_change(self, value):
        """监控滚动条位置变化"""
        scrollbar = self.output_text.verticalScrollBar()
        # 如果滚动到底部，启用自动滚动
        if value == scrollbar.maximum():
            self.auto_scroll = True
        # 如果用户向上滚动，禁用自动滚动
        elif self.auto_scroll and value < scrollbar.maximum():
            self.auto_scroll = False

    def slider_changed(self, value):
        if self.running_task:
            return
        if self.video_cap is not None and self.video_cap.isOpened():
            self.video_cap.set(cv2.CAP_PROP_POS_FRAMES, value - 1)
            ret, frame = self.video_cap.read()
            if ret:
                # 更新预览图像
                self.update_preview(frame)

    def ab_sections_changed(self, ab_sections):
        get_current_task_index = self.task_list_component.get_current_task_index()
        if get_current_task_index == -1:
            return
        self.task_list_component.update_task_option(
            get_current_task_index, TaskOptions.AB_SECTIONS, ab_sections
        )

    def selections_changed(self, selections):
        get_current_task_index = self.task_list_component.get_current_task_index()
        if get_current_task_index == -1:
            return
        self.task_list_component.update_task_option(
            get_current_task_index, TaskOptions.SUB_AREAS, selections
        )

    def on_task_selected(self, index, file_path):
        """处理任务被选中事件

        Args:
            index: 任务索引
            file_path: 文件路径
        """
        # 加载选中的视频进行预览
        if not self.load_video(file_path):
            return None
        ab_sections = self.task_list_component.get_task_option(
            index, TaskOptions.AB_SECTIONS, []
        )
        self.video_display_component.set_ab_sections(ab_sections)
        return self.apply_task_selection(index)

    def apply_task_selection(self, index):
        """
        从任务列表中获取选区信息
        如果选区信息不存在, 则从已设置的选区中加载
        如果仍然不存在已设置选区则从配置文件中加载
        """
        selections = self.task_list_component.get_task_option(
            index, TaskOptions.SUB_AREAS, []
        )
        # 优先从已设置选区中加载
        if len(selections) <= 0:
            tasks = self.task_list_component.get_all_tasks()
            for i, _ in enumerate(tasks):
                selections = self.task_list_component.get_task_option(
                    i, TaskOptions.SUB_AREAS, []
                ).copy()
                if len(selections) > 0:
                    self.append_output("update subarea", selections)
                    self.task_list_component.update_task_option(
                        index, TaskOptions.SUB_AREAS, selections
                    )
                    break

        if len(selections) <= 0:
            selections = self.video_display_component.load_selections_from_config() or []

        self.video_display_component.set_selection_rects(selections)
        self.task_list_component.update_task_option(
            index, TaskOptions.SUB_AREAS, selections
        )
        return selections

    def on_task_deleted(self, index):
        """处理任务被删除事件

        Args:
            index: 任务索引
        """
        # 如果删除的是正在处理的任务，则需要更新状态
        if index == self.current_processing_task_index:
            self.current_processing_task_index = -1
        elif index < self.current_processing_task_index:
            self.current_processing_task_index -= 1

        task = self.task_list_component.get_task(0)
        if task:
            # 如果还有任务，选中第一个
            self.task_list_component.select_task(0)

    def update_preview(self, frame):
        # 先缩放图像
        resized_frame = self._img_resize(frame)

        # 设置视频参数
        self.video_display_component.set_video_parameters(
            self.frame_width,
            self.frame_height,
            self.scaled_width if hasattr(self, "scaled_width") else None,
            self.scaled_height if hasattr(self, "scaled_height") else None,
            self.border_left if hasattr(self, "border_left") else 0,
            self.border_top if hasattr(self, "border_top") else 0,
            self.fps if self.fps is not None else 30,
        )

        # 更新视频显示（这会同时保存current_pixmap）
        self.video_display_component.update_video_display(resized_frame)

    def _img_resize(self, image):
        height, width = image.shape[:2]

        video_preview_width = self.video_display_component.video_preview_width
        video_preview_height = self.video_display_component.video_preview_height
        # 计算等比缩放后的尺寸
        target_ratio = video_preview_width / video_preview_height
        image_ratio = width / height

        if image_ratio > target_ratio:
            # 宽度适配，高度按比例缩放
            new_width = video_preview_width
            new_height = int(new_width / image_ratio)
            top_border = (video_preview_height - new_height) // 2
            bottom_border = video_preview_height - new_height - top_border
            left_border = 0
            right_border = 0
        else:
            # 高度适配，宽度按比例缩放
            new_height = video_preview_height
            new_width = int(new_height * image_ratio)
            left_border = (video_preview_width - new_width) // 2
            right_border = video_preview_width - new_width - left_border
            top_border = 0
            bottom_border = 0

        # 先缩放图像
        resized = cv2.resize(image, (new_width, new_height))

        # 添加黑边以填充到目标尺寸
        padded = cv2.copyMakeBorder(
            resized,
            top_border,
            bottom_border,
            left_border,
            right_border,
            cv2.BORDER_CONSTANT,
            value=[0, 0, 0],
        )

        # 保存边框信息，用于坐标转换
        self.border_left = left_border / video_preview_width
        self.border_right = right_border / video_preview_width
        self.border_top = top_border / video_preview_height
        self.border_bottom = bottom_border / video_preview_height
        self.original_width = width
        self.original_height = height
        self.is_vertical = width < height
        self.scaled_width = new_width / video_preview_width
        self.scaled_height = new_height / video_preview_height

        return padded

    def stop_button_clicked(self):
        self.process_timer.stop()
        manager = ProcessManager.instance()
        for pid in self.child_process_ids:
            manager.terminate_by_pid(pid)
        if self.running_process is not None:
            manager.terminate_by_process(self.running_process)
        self.task_list_component.update_task_status(
            self.current_processing_task_index, TaskStatus.PENDING
        )
        self.release_extractor()
        self.processing_finished()

    def run_button_clicked(self):
        if self.running_task:
            return
        if not self.task_list_component.get_pending_tasks():
            self.append_output(tr["SubtitleExtractorGUI"]["OpenVideoFirst"])
            return

        self.running_task = True
        self.run_button.setVisible(False)
        self.stop_button.setVisible(True)
        self.start_next_task()

    def start_next_task(self):
        for index, task in self.task_list_component.get_pending_tasks():
            self.current_processing_task_index = index
            try:
                self.task_list_component.set_current_task(index)
                subtitle_areas = self.on_task_selected(index, task.path)
                if not subtitle_areas:
                    message = (
                        "OpenVideoFailed" if subtitle_areas is None else "SelectSubtitleArea"
                    )
                    self.append_output(tr["SubtitleExtractorGUI"][message].format(task.path))
                    self.task_list_component.update_task_status(index, TaskStatus.FAILED)
                    continue

                self.video_display_component.save_selections_to_config()
                self.task_list_component.update_task_progress(index, 0)
                self.task_list_component.update_task_status(index, TaskStatus.PROCESSING)
                options = task.options.copy()
                areas = self.video_display_component.preview_coordinates_to_video_coordinates(
                    subtitle_areas
                )
                options[TaskOptions.SUB_AREAS.value] = areas[0] if areas else None
                task.output_path = None
                self.run_subtitle_extractor_process(
                    task.path, task.output_path, options
                )
                return
            except Exception as error:
                traceback.print_exc()
                self.on_task_error(error)
                self.release_extractor()
        self.processing_finished()

    @staticmethod
    def extractor_process(
        queue, video_path, output_path, options, extraction_options, messages
    ):
        """
        在子进程中执行字幕提取的函数

        Args:
            video_path: 视频文件路径
            output_path: 输出文件路径
            options: 选项
        """
        published_path = None
        try:
            from backend.main import SubtitleExtractor

            sr = SubtitleExtractor(
                video_path, options=extraction_options, messages=messages
            )
            sr.subtitle_output_path = output_path
            for key in options:
                setattr(sr, key, options[key])
            sr.add_progress_listener(
                lambda progress_ocr, progress_frame_extract, progress_total, isFinished, progress_post=0: (
                    SubtitleExtractorRemoteCall.remote_call_update_progress(
                        queue,
                        progress_ocr,
                        progress_frame_extract,
                        progress_total,
                        isFinished,
                        progress_post,
                    )
                )
            )
            sr.append_output = lambda *args: (
                SubtitleExtractorRemoteCall.remote_call_append_log(queue, args)
            )
            sr.manage_process = lambda pid: (
                SubtitleExtractorRemoteCall.remote_call_manage_process(queue, pid)
            )
            sr.run()
            published_path = sr.subtitle_output_path
        except Exception as error:
            SubtitleExtractorRemoteCall.remote_call_catch_error(queue, str(error))
            raise
        finally:
            SubtitleExtractorRemoteCall.remote_call_finish(queue, published_path)
            ProcessManager.instance().terminate_all()

    def run_subtitle_extractor_process(self, video_path, output_path, options):
        self.remote_call = SubtitleExtractorRemoteCall()
        self.remote_call.register_update_progress_callback(self.update_progress)
        self.remote_call.register_log_callback(lambda args: self.append_output(*args))
        self.remote_call.register_manage_process_callback(self.track_child_process)
        self.remote_call.register_error_callback(self.on_task_error)
        process = multiprocessing.Process(
            target=HomeInterface.extractor_process,
            args=(
                self.remote_call.queue,
                video_path,
                output_path,
                options,
                config.extraction_options(),
                tr["Main"],
            ),
        )
        process.start()
        self.running_process = process
        ProcessManager.instance().add_process(process, name=process.pid)
        self.process_timer.start()

    def track_child_process(self, pid):
        ProcessManager.instance().add_pid(pid, name=pid)
        self.child_process_ids.add(pid)

    def poll_extractor(self):
        process = self.running_process
        remote_call = self.remote_call
        if process is None or remote_call is None:
            return
        exit_code = process.exitcode
        if not remote_call.dispatch_pending() or exit_code is None:
            return

        self.process_timer.stop()
        print(f"Process exited with code {exit_code}")
        index = self.current_processing_task_index
        task = self.task_list_component.get_task(index)
        if task and task.status == TaskStatus.PROCESSING:
            if exit_code == 0 and remote_call.output_path:
                task.output_path = remote_call.output_path
                self.task_list_component.update_task_progress(index, 100)
                self.task_list_component.update_task_status(index, TaskStatus.COMPLETED)
            elif exit_code == 0:
                self.on_task_error("The extractor exited without publishing subtitles.")
            else:
                self.on_task_error(f"Process exited with code {exit_code}")
        self.release_extractor()
        self.start_next_task()

    def release_extractor(self):
        manager = ProcessManager.instance()
        if self.running_process is not None:
            process = self.running_process
            manager.remove_process(process.pid)
            process.join()
            process.close()
            self.running_process = None
        for pid in self.child_process_ids:
            manager.remove_process(pid)
        self.child_process_ids.clear()
        if self.remote_call is not None:
            self.remote_call.close()
            self.remote_call = None
        self.current_processing_task_index = -1

    def processing_finished(self):
        self.running_task = False
        self.run_button.setVisible(True)
        self.stop_button.setVisible(False)
        self.current_processing_task_index = -1
        with QSignalBlocker(self.video_slider):
            self.video_slider.setValue(1)

    def update_progress(
        self, progress_remover, progress_finder, progress_total, isFinished, progress_post=0
    ):
        index = self.current_processing_task_index
        task = self.task_list_component.get_task(index)
        if task is None or task.status != TaskStatus.PROCESSING:
            return
        if self.task_list_component.get_current_task_index() == index:
            pos = min(self.frame_count, int(progress_remover / 100 * self.frame_count) + 1)
            with QSignalBlocker(self.video_slider):
                self.video_slider.setValue(pos)

        displayed = min(
            100, int(progress_remover * 0.9 + progress_finder * 0.05 + progress_post * 0.05)
        )
        if displayed > task.progress:
            self.task_list_component.update_task_progress(index, displayed)

    def append_output(self, *args):
        """添加文本到输出区域并控制滚动
        Args:
            *args: 要输出的内容，多个参数将用空格连接
        """
        text = " ".join(str(arg) for arg in args).rstrip()

        # 根据消息类型选择颜色
        fmt = QTextCharFormat()
        if "【完成】" in text or "【结束】" in text:
            fmt.setForeground(QColor("#10b981"))
        elif "【处理中】" in text:
            fmt.setForeground(QColor("#3b82f6"))
        elif "【警告】" in text or "【重要提示】" in text:
            fmt.setForeground(QColor("#f59e0b"))
        elif text.startswith("---"):
            fmt.setForeground(QColor("#d1d5db"))
        elif "成功打开视频" in text:
            fmt.setForeground(QColor("#10b981"))
        elif (
            "无法打开视频" in text
            or "请先打开视频" in text
            or "错误" in text
            or "Error" in text
        ):
            fmt.setForeground(QColor("#ef4444"))
        elif text.startswith("  "):
            fmt.setForeground(QColor("#6b7280"))

        cursor = self.output_text.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(text + "\n", fmt)
        print(*args)  # 保持原始的 print 行为
        # 如果启用了自动滚动，则滚动到底部
        if self.auto_scroll:
            scrollbar = self.output_text.verticalScrollBar()
            scrollbar.setValue(scrollbar.maximum())

    def on_task_error(self, e):
        self.append_output(
            tr["SubtitleExtractorGUI"]["ErrorDuringProcessing"].format(str(e))
        )
        if self.current_processing_task_index >= 0:
            self.task_list_component.update_task_status(
                self.current_processing_task_index, TaskStatus.FAILED
            )

    def load_video(self, video_path):
        self.video_path = video_path
        if self.video_cap:
            self.video_cap.release()
            self.video_cap = None
        self.video_cap = cv2.VideoCapture(self.video_path)
        try:
            metadata = read_video_metadata(self.video_cap, video_path)
        except RuntimeError as error:
            self.append_output(str(error))
            self.video_cap.release()
            self.video_cap = None
            return False
        ret, frame = self.video_cap.read()
        if not ret:
            self.video_cap.release()
            self.video_cap = None
            return False
        self.frame_count, self.fps, self.frame_width, self.frame_height = metadata

        with QSignalBlocker(self.video_slider):
            self.video_slider.setMaximum(self.frame_count)
            self.video_slider.setValue(1)
        self.update_preview(frame)
        self.video_display_component.set_dragger_enabled(True)
        return True

    def open_file(self):
        files, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self,
            tr["SubtitleExtractorGUI"]["Open"],
            "",
            "All Files (*.*);;MP4 Files (*.mp4);;FLV Files (*.flv);;WMV Files (*.wmv);;AVI Files (*.avi)",
        )
        if files:
            files_loaded = []
            # 倒序打开, 确保第一个视频截图显示在屏幕上
            for path in reversed(files):
                if self.load_video(path):
                    self.append_output(
                        f"{tr['SubtitleExtractorGUI']['OpenVideoSuccess']}: {path}"
                    )
                    files_loaded.append(path)
                else:
                    self.append_output(
                        f"{tr['SubtitleExtractorGUI']['OpenVideoFailed']}: {path}"
                    )
            # 正序添加, 确保任务列表顺序一致
            for path in reversed(files_loaded):
                # 添加到任务列表
                self.task_list_component.add_task(path)
            index = max(0, self.task_list_component.find_task_index_by_path(path))
            self.task_list_component.select_task(index)

    def closeEvent(self, event):
        """窗口关闭时断开信号连接"""
        try:
            # 断开信号连接
            if self.running_task:
                self.stop_button_clicked()
            self.video_display_component.video_slider.valueChanged.disconnect(
                self.slider_changed
            )
            self.video_display_component.ab_sections_changed.disconnect(
                self.ab_sections_changed
            )
            self.video_display_component.selections_changed.disconnect(
                self.selections_changed
            )
            # 释放视频资源
            if self.video_cap:
                self.video_cap.release()
                self.video_cap = None

            # 确保所有子进程都已终止
            ProcessManager.instance().terminate_all()
        except Exception as e:
            print("Error during close window:", e)
        super().closeEvent(event)
