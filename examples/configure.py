"""Configure an MC2000B with the supplied MC1F10HP blade and run it."""

from __future__ import annotations

import argparse
import os
import sys

import pyvisa

from thorlabs_mc2000b import MC2000B


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("resource_name", help='VISA name, such as "ASRL2::INSTR"')
    parser.add_argument("--timeout", type=int, default=2000, help="VISA timeout in ms")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    return args


def read_key() -> str:
    """Read one key without waiting for Enter when attached to a terminal."""
    if os.name == "nt" and sys.stdin.isatty():
        import msvcrt

        key = msvcrt.getwch()
        if key == "\x03":
            raise KeyboardInterrupt
        return key

    if os.name != "nt" and sys.stdin.isatty():
        import termios
        import tty

        fd = sys.stdin.fileno()
        old_settings = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            return sys.stdin.read(1)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)

    # For redirected input, consume one character. EOF is returned unchanged
    # so the caller can stop safely instead of waiting for a key.
    return sys.stdin.read(1)


def main() -> int:
    args = parse_args()

    manager = pyvisa.ResourceManager("@py")
    with MC2000B() as chopper:
        chopper.connect(args.resource_name, resource_manager=manager, timeout=args.timeout)
        try:
            print(f"Connected to {chopper.identity}")
            chopper.enable = False

            # This selects the blade type in the controller. Install the
            # matching physical blade before running this example.
            chopper.blade = 6  # MC1F10HP
            chopper.reference = 0  # INT-OUTER for MC1F10HP
            chopper.reference_output = 2  # INNER for MC1F10HP
            chopper.frequency = 100.0  # Hz (within its 20 Hz–1 kHz inner range)
            chopper.phase = 0.0  # degrees

            print(f"Blade: {chopper.blade_name} (index {chopper.blade})")
            print(f"Reference mode: {chopper.reference} (0 = INT-OUTER)")
            print(f"Reference output mode: {chopper.reference_output} (2 = INNER)")
            print(f"Frequency: {chopper.frequency:g} Hz")
            print(f"Reference output frequency: {chopper.reference_output_frequency:g} Hz")
            print(f"Phase: {chopper.phase:g} degrees")

            print("Press Enter to start; any other key aborts: ", end="", flush=True)
            key = read_key()
            print()
            if key not in ("\r", "\n"):
                print("Aborted; chopper remains disabled.")
                return 1

            chopper.enable = True
            print("Chopper enabled. Press any key to stop (Ctrl-C also works).")
            if read_key() == "":
                print("No input available; stopping chopper.")
        except KeyboardInterrupt:
            print("Stopping chopper...")
        finally:
            # Disconnect alone does not stop the motor.
            chopper.enable = False
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
