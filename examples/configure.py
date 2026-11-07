"""Configure an MC2000B with the supplied MC1F10HP blade and run it."""

from __future__ import annotations

import argparse
import time

import pyvisa

from thorlabs_mc2000b import MC2000B, Blade, ReferenceInputMode, ReferenceOutputMode


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("resource_name", help='VISA name, such as "ASRL2::INSTR"')
    parser.add_argument("--timeout", type=int, default=2000, help="VISA timeout in ms")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    return args


def main() -> int:
    args = parse_args()

    manager = pyvisa.ResourceManager("@py")
    with MC2000B() as chopper:
        chopper.connect(
            args.resource_name, resource_manager=manager, timeout=args.timeout
        )
        try:
            print(f"Connected to {chopper.identity}")
            chopper.enable = False

            # This selects the blade type in the controller. Install the
            # matching physical blade before running this example.
            chopper.blade = Blade.MC1F10HP
            chopper.reference_input_mode = ReferenceInputMode.INTERNAL_OUTER
            chopper.reference_output_mode = ReferenceOutputMode.INNER
            chopper.frequency = 100.0  # Hz (within its 20 Hz–1 kHz inner range)
            chopper.phase = 0.0  # degrees

            print(f"Blade: {chopper.blade_name} (index {chopper.blade})")
            print(f"Blade geometry: {chopper.blade.geometry}")
            print(
                "Available reference input modes: "
                f"{chopper.available_reference_input_modes}"
            )
            print(f"Reference mode: {chopper.reference_input_mode.name}")
            print(f"Reference output mode: {chopper.reference_output_mode.name}")
            print(f"Frequency: {chopper.frequency:g} Hz")
            print(
                f"Reference output frequency: {chopper.reference_output_frequency:g} Hz"
            )
            print(f"Phase: {chopper.phase:g} degrees")

            try:
                response = input(
                    "Press Enter to start the chopper. Press Ctrl+C to abort."
                )
            except EOFError:
                print("\nNo input received; chopper remains disabled.")
                return 1
            if response:
                print("Aborted; chopper remains disabled.")
                return 1

            chopper.enable = True
            print("Chopper enabled for 5 seconds. Press Ctrl+C to stop early.")
            time.sleep(5)
            print("Stopping chopper.")
        except KeyboardInterrupt:
            print("Stopping chopper...")
        finally:
            # Disconnect alone does not stop the motor.
            chopper.enable = False
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
