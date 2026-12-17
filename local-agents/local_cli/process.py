"""Run bounded CLI subprocesses and terminate their process groups on cancellation."""

import asyncio
import os
import signal
from pathlib import Path


async def _read(stream: asyncio.StreamReader, limit: int) -> bytes:
    chunks = []
    size = 0
    while chunk := await stream.read(65536):
        size += len(chunk)
        if size > limit:
            raise RuntimeError(f"CLI output exceeded {limit} bytes")
        chunks.append(chunk)
    return b"".join(chunks)


async def _write(stream: asyncio.StreamWriter, data: bytes) -> None:
    try:
        stream.write(data)
        await stream.drain()
    except (BrokenPipeError, ConnectionResetError):
        pass
    finally:
        stream.close()


def _signal(process: asyncio.subprocess.Process, sig: int) -> None:
    try:
        if os.name == "posix":
            os.killpg(process.pid, sig)
        elif process.returncode is None:
            process.kill()
    except ProcessLookupError:
        pass


async def run_cli(
    argv: list[str],
    prompt: bytes,
    cwd: Path,
    timeout: float,
    output_limit: int = 16 * 1024 * 1024,
) -> str:
    """Return stdout, failing on timeout, oversized output or a nonzero exit."""
    process = await asyncio.create_subprocess_exec(
        *argv,
        cwd=cwd,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=os.name == "posix",
    )
    tasks = [
        asyncio.create_task(_read(process.stdout, output_limit)),
        asyncio.create_task(_read(process.stderr, output_limit)),
        asyncio.create_task(_write(process.stdin, prompt)),
        asyncio.create_task(process.wait()),
    ]
    successful = False
    try:
        stdout, stderr, _, code = await asyncio.wait_for(
            asyncio.gather(*tasks), timeout=timeout
        )
        if code != 0:
            detail = (stderr or stdout).decode("utf-8", errors="replace")[-4096:]
            raise RuntimeError(f"{Path(argv[0]).name} exited {code}: {detail}")
        text = stdout.decode("utf-8", errors="strict")
        successful = True
        return text
    finally:
        if not successful:
            _signal(process, signal.SIGTERM)
            try:
                await asyncio.wait_for(process.wait(), timeout=2)
            except asyncio.TimeoutError:
                pass
            _signal(process, signal.SIGKILL)
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await process.wait()
