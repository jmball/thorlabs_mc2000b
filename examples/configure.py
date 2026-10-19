"""Configure an MC2000B with the supplied MC1F10HP blade and run it."""

from __future__ import annotations

import argparse
from contextlib import closing

import pyvisa

from thorlabs_mc2000b import MC2000B


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("resource_name", help='VISA name, such as "ASRL2::INSTR"')
    parser.add_argument("--timeout", type=int, default=2000, help="VISA timeout in ms")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")

    # ResourceManager does not implement a context manager; closing it here
    # also closes the backend after the instrument session has been released.
    with closing(pyvisa.ResourceManager("@py")) as manager:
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

                chopper.enable = True
                print("Chopper enabled. Press Enter to stop (Ctrl-C also works).")
                input()
            except KeyboardInterrupt:
                print("Stopping chopper...")
            finally:
                # Disconnect alone does not stop the motor.
                chopper.enable = False
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
