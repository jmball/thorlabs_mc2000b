"""Small command-line example for an MC2000B connected by USB serial."""

from __future__ import annotations

import argparse

import pyvisa

from thorlabs_mc2000b import MC2000B


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("resource_name", help='VISA name, such as "ASRL2::INSTR"')
    parser.add_argument("--timeout", type=int, default=2000, help="VISA timeout in ms")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")

    with MC2000B() as chopper:
        chopper.connect(
            args.resource_name,
            resource_manager=pyvisa.ResourceManager("@py"),
            timeout=args.timeout,
        )
        print(chopper.get_identification())
        print(f"Frequency: {chopper.frequency:g} Hz")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
