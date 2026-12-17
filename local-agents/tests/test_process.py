import asyncio
import json
import os
import signal
import sys
import unittest
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory

from local_cli.process import run_cli


def alive(pid):
    state = Path(f"/proc/{pid}/stat")
    try:
        return state.read_text(encoding="utf-8").split()[2] != "Z"
    except FileNotFoundError:
        return False


class ProcessTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdin_large_prompt_and_working_directory(self):
        with TemporaryDirectory(prefix="cli space ") as directory:
            prompt = ("中文 $(touch sentinel) `id`\n" * 20000).encode()
            code = "import os,sys,json; data=sys.stdin.buffer.read(); print(json.dumps([os.getcwd(),len(data)]))"
            stdout = await run_cli(
                [sys.executable, "-c", code], prompt, Path(directory), 5
            )
            self.assertEqual(json.loads(stdout), [directory, len(prompt)])
            self.assertFalse((Path(directory) / "sentinel").exists())

    async def test_reports_nonzero_and_output_limit(self):
        with self.assertRaisesRegex(RuntimeError, "exited 3: login required"):
            await run_cli(
                [
                    sys.executable,
                    "-c",
                    'import sys; sys.stderr.write("login required"); sys.exit(3)',
                ],
                b"",
                Path.cwd(),
                5,
            )
        with self.assertRaisesRegex(RuntimeError, "exceeded"):
            await run_cli(
                [sys.executable, "-c", 'print("x"*100000)'],
                b"",
                Path.cwd(),
                5,
                output_limit=100,
            )

    async def test_timeout_cleans_descendant_even_after_parent_exits(self):
        with TemporaryDirectory() as directory:
            marker = Path(directory) / "pid"
            code = (
                "import subprocess,sys,pathlib; "
                'child=subprocess.Popen([sys.executable,"-c","import time; time.sleep(60)"]); '
                'pathlib.Path(sys.argv[1]).write_text(str(child.pid),encoding="utf-8")'
            )
            pid = None
            try:
                with self.assertRaises(asyncio.TimeoutError):
                    await run_cli(
                        [sys.executable, "-c", code, str(marker)],
                        b"",
                        Path(directory),
                        0.3,
                    )
                pid = int(marker.read_text(encoding="utf-8"))
                for _ in range(30):
                    if not alive(pid):
                        break
                    await asyncio.sleep(0.01)
                self.assertFalse(alive(pid), "timed-out CLI left an orphan process")
            finally:
                if pid is not None and alive(pid):
                    with suppress(ProcessLookupError):
                        os.kill(pid, signal.SIGKILL)

    async def test_cancellation_cleans_running_cli(self):
        with TemporaryDirectory() as directory:
            marker = Path(directory) / "pid"
            code = 'import os,time,pathlib,sys; pathlib.Path(sys.argv[1]).write_text(str(os.getpid()),encoding="utf-8"); time.sleep(60)'
            task = asyncio.create_task(
                run_cli(
                    [sys.executable, "-c", code, str(marker)], b"", Path(directory), 60
                )
            )
            try:
                for _ in range(200):
                    if marker.exists():
                        break
                    await asyncio.sleep(0.01)
                self.assertTrue(marker.exists())
                pid = int(marker.read_text(encoding="utf-8"))
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                self.assertFalse(alive(pid))
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
