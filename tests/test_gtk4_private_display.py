import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "gtk4/embedding"))
from private_display import display_number
from private_runtime import require_resource_limits


class DisplayStartupTests(unittest.TestCase):
    def test_scope_requires_effective_cpu_memory_and_task_limits(self):
        values = {
            "cgroup": "0::/user.slice/private.scope",
            "memory.max": "805306368",
            "pids.max": "96",
            "cpu.max": "100000 100000",
        }

        def read(path):
            if path.name not in values:
                raise FileNotFoundError(path)
            return values[path.name]

        with patch.object(Path, "read_text", read):
            require_resource_limits()
            for key, value in (
                ("cpu.max", None),
                ("cpu.max", "max 100000"),
                ("cpu.max", "200000 100000"),
                ("memory.max", "max"),
                ("pids.max", "97"),
                ("cgroup", "0::/"),
            ):
                with self.subTest(key=key, value=value), patch.dict(values):
                    if value is None:
                        del values[key]
                    else:
                        values[key] = value
                    with self.assertRaises(ValueError):
                        require_resource_limits()

    def test_digits_and_terminator_can_arrive_in_separate_reads(self):
        read, write = os.pipe()
        real_read = os.read
        try:
            os.write(write, b"123\n")
            with patch("private_display.os.read", lambda fd, count: real_read(fd, 1)):
                self.assertEqual(display_number(read), b"123")
        finally:
            os.close(read)
            os.close(write)

    def test_partial_eof_oversize_and_invalid_responses_fail_closed(self):
        for response in (b"", b"12", b"1234567\n", b"x\n"):
            with self.subTest(response=response):
                read, write = os.pipe()
                os.write(write, response)
                os.close(write)
                try:
                    with self.assertRaises(RuntimeError):
                        display_number(read)
                finally:
                    os.close(read)

    def test_stalled_partial_response_keeps_the_original_deadline(self):
        read, write = os.pipe()
        try:
            os.write(write, b"12")
            with self.assertRaises(TimeoutError):
                display_number(read, timeout=0.01)
        finally:
            os.close(read)
            os.close(write)
