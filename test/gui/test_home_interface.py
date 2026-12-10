import unittest
from unittest.mock import Mock

from ui.home_interface import HomeInterface, TaskStatus


class HomeInterfaceTests(unittest.TestCase):
    def test_gui_does_not_complete_a_task_without_a_published_path(self):
        interface = Mock()
        interface.remote_call.exit_code = 0
        interface.remote_call.dispatch_pending.return_value = True
        interface.remote_call.output_path = None
        task = interface.task_list_component.get_task.return_value
        task.status = TaskStatus.PROCESSING

        HomeInterface.poll_extractor(interface)

        interface.on_task_error.assert_called_once()
        interface.task_list_component.update_task_status.assert_not_called()
