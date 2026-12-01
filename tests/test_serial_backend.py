"""Exercise real PyVISA/pyserial framing with a local terminal emulator."""

import os
import select
import sys
import threading
from contextlib import closing

import pytest
import pyvisa

from thorlabs_mc2000b import MC2000B


@pytest.mark.skipif(sys.platform != "linux", reason="Uses Linux pseudo-terminals")
def test_serial_backend_consumes_prompt_terminated_responses():
    import pty

    master, slave = pty.openpty()
    stopped = threading.Event()
    commands = []
    replies = {
        "id?": "THORLABS MC2000B 2.1",
        "verbose=0": "",
        "freq?": "125.5",
        "blade?": "1",
        "freq=200": "",
        "enable?": "0",
    }
    # Firmware 4.16 echoes each command, and error text contains a prompt.

    def emulate():
        pending = b""
        while not stopped.is_set():
            ready, _, _ = select.select([master], [], [], 0.05)
            if not ready:
                continue
            pending += os.read(master, 4096)
            while b"\r" in pending:
                command, pending = pending.split(b"\r", 1)
                command = command.decode("ascii")
                commands.append(command)
                reply = replies.get(command, "Command error> CMD_NOT_DEFINED")
                frame = command + "\r" + (reply + "\r" if reply else "") + "> "
                os.write(master, frame.encode("ascii"))

    worker = threading.Thread(target=emulate, daemon=True)
    worker.start()
    try:
        with closing(pyvisa.ResourceManager("@py")) as manager, MC2000B() as device:
            device.connect(
                f"ASRL{os.ttyname(slave)}::INSTR",
                resource_manager=manager,
                timeout=300,
            )
            assert device.frequency == 125.5
            with pytest.raises(RuntimeError, match="CMD_NOT_DEFINED"):
                device._query("bogus?")
            device.frequency = 200
            assert device.enable is False
        assert commands == [
            "id?",
            "verbose=0",
            "freq?",
            "bogus?",
            "blade?",
            "freq=200",
            "enable?",
        ]
    finally:
        stopped.set()
        worker.join(timeout=2)
        os.close(master)
        os.close(slave)
